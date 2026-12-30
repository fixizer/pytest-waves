#!/usr/bin/env python3
"""Mutation check: do the tests notice when the implementation breaks a rule?

Usage
    python tests/mutation_check.py [--workers N] [--part K/N] [WORD ...]

Every entry of MUTATIONS is one small change to the implementation that breaks
one rule of pytest-waves.  For each entry the script copies src/ to a temporary
directory, makes the change in the copy and runs the tests against the copy.
The tests have to fail then.  Nothing in the repository is changed.  The runs
keep their temporary files in that directory as well, so whatever a change
makes the plugin leave behind goes away with the copies.

The first run is the control: the copy without a change, which has to pass.
When words are given, only the entries with one of the words in their name
are run after it.

A run of all tests spreads them over four workers of pytest-xdist (-n 4), or
over as many as --workers gives, which changes how long the run takes and which
tests run beside each other, and nothing else.  When tests fail in that of an
entry, the script looks a second time: it runs all tests that failed once more
alone, in one run without -n, against the same copy.  A kill rests on this
second look: it holds when at least one of the tests fails again, and those
that do are the ones that the line of the entry counts and lists.  When none
fails again, all tests run once without -n against the copy.  If they pass, the
entry has survived; if some fail, they get a second look as well, and the kill
holds when one of them fails again.  In each of these cases the script prints
one more line right before that of the entry, "not again: ...", with the tests
that failed in the first run and in no second look: a test that fails by
chance, or only beside others.  The report of a check names the entries that
have such a line, if the line of the entry counts.

With --part K/N, only part K of N of these entries is run, after its own
control run: of the n entries that the words select (the whole list without
words), those at positions (K-1)*n//N to K*n//N - 1, counted from 0, in list
order.  So the N parts of one split hold every entry exactly once.  N decides
how much runs again when the control of a part fails, and in a full check how
long a machine works before it reads its records again.

A verdict belongs to an entry, not to a part.  A full check has passed for a
commit when every entry of the list has the verdict "killed" and that verdict
holds on the commit: it was got there, or on an earlier commit since which
neither the code nor the entry nor the tests that failed under it have
changed.  An entry that is not killed, and the entries without a line of a
part that was cut off, run again by name.  Section 6 of
docs/design/pytest-waves-architecture-plan.md has the rule in full and the
procedure of a full check: what to look at before and after each part, and
when a line does not count.  tests/mutation_part.py runs one part and keeps
the record that the procedure asks for; tests/mutation_machines.py has several
machines work through the parts; tests/mutation_records.py reads the records;
and tests/mutation_list.py checks that every entry applies exactly once and
compiles, and compares the code with that of an earlier commit.
tests/mutation_sweep.py is no part of a full check: it runs each entry only
against tests that failed under it before.

What a line of the output says
    ok        the control passed
    killed    tests failed, as they should, and failed again in a second look;
              the first of these are listed
    SURVIVED  all tests passed, or none of those that failed did so again, so
              no test covers the rule.  If the documents describe the behavior,
              add a test; if they do not, remove the code; if the change does
              not change behavior, remove the entry
    STALE     the text to change is not in the source exactly once.  The source
              has changed: bring the entry up to date
    BROKEN    pytest gave no test result: a run of all tests ended with another
              exit code than 0 or 1, or with 1 and no failing test, or, after a
              run without -n in which tests failed, the second look did.  The
              change breaks more than a rule, for example the import of the
              plugin or of a test module, and so shows nothing.  (With -n,
              pytest-xdist goes on after a test module that it cannot collect
              and ends with 1; the second look and the run without -n then end
              with 2.)
    not again (before the line of an entry) see above

The exit code is 0 if the control passed and every entry that was run was
killed.

A change can make a parallel run hang, for example when a worker waits for an
item that the scheduler never sends.  tests/conftest.py interrupts such a run
after 20 seconds (not on Windows), so the test that started it fails and the
change is killed.  Such an entry takes longer than the others.  On Windows
nothing interrupts such a run, and the check would hang at that entry: run
it on Linux or macOS.

Keeping the list
    The entries follow the source line by line, so they change with it.  New
    code gets one entry for each rule it keeps: take a check out, drop a
    condition, use a neighboring value instead of the right one.  A change
    that crashes, as by reading an attribute of None, shows nothing of the
    rule: the crash is what the tests notice.  Look at the killed entries as
    well: if nearly all tests fail, the change broke the plugin as a whole
    rather than one rule.  The second look gives the node ids of the tests back
    to pytest, which runs none of them if it does not find one: no id of a test
    has " - " in it, where the script cuts a line of pytest's summary.

The runs of the tests get the environment of the script.  Some variables
change what they do: with FORCE_COLOR or PY_COLORS=1 set, for example, pytest
colours its summary, the script finds no failing test in it, and every entry
is BROKEN while the control passes.  tests/mutation_part.py takes out of its
environment the variables that are known to change the runs.

The tests run against the copy because PYTHONPATH points to it: Python looks
there before it looks where "pip install -e ." put the package.  The workers of
a run import the package from the copy as well: pytest-xdist starts them with
the search path of the process that starts them.  The script checks both before
the first run, the second in workers of a run of the tests.

The plugin is loaded into the run of the tests itself as well.  That run gets
--no-waves, so that a change shows only in the runs that the tests start
themselves, and a test has to be what notices it.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[1]


class Mutation(NamedTuple):
    #: The rule that is broken.
    name: str
    #: The module of src/pytest_waves that is changed.
    file: str
    #: Text that occurs in the module exactly once, and the text that takes its place.
    old: str
    new: str


MUTATIONS = [
    # plugin.py: turning off, order, blocking
    Mutation(
        "--no-waves ignored",
        "plugin.py",
        '    if not config.getoption("no_waves"):\n        config',
        "    if True:\n        config",
    ),
    Mutation(
        "order applied after other plugins have seen the tests (collection_finish without tryfirst)",
        "plugin.py",
        "    @pytest.hookimpl(tryfirst=True)\n    def pytest_collection_finish",
        "    def pytest_collection_finish",
    ),
    Mutation(
        "blocked test skipped after other setup hooks (runtest_setup without tryfirst)",
        "plugin.py",
        "    @pytest.hookimpl(tryfirst=True)\n    def pytest_runtest_setup",
        "    def pytest_runtest_setup",
    ),
    Mutation(
        "blocked tests not skipped",
        "plugin.py",
        "        if cause is not None:\n"
        "            self._skips[test] = {",
        "        if False:\n"
        "            self._skips[test] = {",
    ),
    Mutation(
        "skip of a blocked test reported at the location of the test, so -rs prints one line for each blocked test",
        "plugin.py",
        '            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")\n',
        "            raise pytest.skip.Exception(\n"
        '                f"wave {wave!r} is blocked: wave {cause!r} failed", _use_item_location=item.reportinfo()[1] is not None\n'
        "            )\n",
    ),
    Mutation(
        "reports not counted",
        "plugin.py",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n",
        "            pass\n",
    ),
    # plugin.py: the stop of a group
    Mutation(
        "tests of a stopped group not skipped",
        "plugin.py",
        "        if failed is not None:\n"
        "            self._skips[test] = {",
        "        if False:\n"
        "            self._skips[test] = {",
    ),
    Mutation(
        "blocked or stopped test that has a skip marker of its own left to that marker",
        "plugin.py",
        "        if wave is None:\n            return\n",
        '        if wave is None or item.get_closest_marker("skip") is not None:\n'
        "            return\n",
    ),
    Mutation(
        "stop of a group checked before the missing verdict and the block",
        "plugin.py",
        "        if self._state is not None:\n            cause = self._state.blocked_by(wave)\n",
        "        group = self.classification.groups[test]\n"
        "        failed = self._failures.first(group) if group in self.classification.stops else None\n"
        "        if failed is not None and (self._failures.first(id(item)) is None or test == self._with_group):\n"
        '            self._skips[test] = {"kind": "stopped", "cause": _place(group.wave, group, failed)}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {failed} failed")\n'
        "        if self._state is not None:\n"
        "            cause = self._state.blocked_by(wave)\n",
    ),
    Mutation(
        "stop of a group checked before the block",
        "plugin.py",
        "        if cause is not None:\n"
        '            self._skips[test] = {"kind": "blocked", "cause": _place(cause, None, None)}\n'
        '            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")\n'
        "        if self._failures.first(id(item)) is not None and test != self._with_group:\n"
        "            return\n"
        "        group = self.classification.groups[test]\n"
        "        failed = self._failures.first(group) if group in self.classification.stops else None\n"
        "        if failed is not None:\n"
        '            self._skips[test] = {"kind": "stopped", "cause": _place(group.wave, group, failed)}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {failed} failed")\n',
        "        group = self.classification.groups[test]\n"
        "        failed = self._failures.first(group) if group in self.classification.stops else None\n"
        "        if failed is not None and (self._failures.first(id(item)) is None or test == self._with_group):\n"
        '            self._skips[test] = {"kind": "stopped", "cause": _place(group.wave, group, failed)}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {failed} failed")\n'
        "        if cause is not None:\n"
        '            self._skips[test] = {"kind": "blocked", "cause": _place(cause, None, None)}\n'
        '            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")\n',
    ),
    Mutation(
        "names of pytest looked up when plugin.py uses them, where a plugin or a fixture that is still set up can have replaced one",
        "plugin.py",
        "pytest = SimpleNamespace(**{name: getattr(pytest, name) for name in pytest.__all__})\n",
        "",
    ),
    Mutation(
        "names of pytest looked up when classify.py uses them, where a plugin can have replaced one",
        "classify.py",
        "pytest = SimpleNamespace(**{name: getattr(pytest, name) for name in pytest.__all__})\n",
        "",
    ),
    Mutation(
        "stop of a group reaches the failed test itself where a plugin runs it once more, as the runner of buildkite-test-collector does (open item 28)",
        "plugin.py",
        "        if self._failures.first(id(item)) is not None and test != self._with_group:\n"
        "            return\n",
        "",
    ),
    Mutation(
        "stop of a group does not reach the failed test where a plugin runs its whole group once more, as pytest-stress does (open item 28)",
        "plugin.py",
        " is not None and test != self._with_group:\n",
        " is not None:\n",
    ),
    Mutation(
        "failed test that comes once more with its group skipped from then on, also where it comes by itself (open item 28)",
        "plugin.py",
        "self._comes_whole(test, after) else None\n",
        "self._comes_whole(test, after) else self._with_group\n",
    ),
    Mutation(
        "test that fails for the first time when its group comes once more skipped where a plugin runs it again at once (open item 28)",
        "plugin.py",
        "self._with_group = test if self._failures.first(id(item)) is not None and self._comes_whole(test, after) else None\n",
        "self._with_group = test if self._comes_whole(test, after) else None\n",
    ),
    Mutation(
        "failed test that comes by itself right after the others of its group taken for one that comes with them (open item 28)",
        "plugin.py",
        "        if test != self._last_pair[1] or id(item) in self._row:\n",
        "        if id(item) in self._row:\n",
    ),
    Mutation(
        "failed test run again where its whole group comes once more in one row with the first time (open item 28)",
        "plugin.py",
        "        if test != self._last_pair[1] or id(item) in self._row:\n",
        "        if test != self._last_pair[1]:\n",
    ),
    Mutation(
        "failed test run again each time where the last test of a run of one group names the first, as with pytest-run-parallel (open item 28)",
        "plugin.py",
        "        if test != self._last_pair[1] or id(item) in self._row:\n",
        "        if test != self._last_pair[1] or after in self._row.values():\n",
    ),
    Mutation(
        "failed test run again each time where its whole group comes and two tests before it have one node id (open item 28)",
        "plugin.py",
        "        if test != self._last_pair[1] or id(item) in self._row:\n",
        "        if test != self._last_pair[1] or test in self._row.values():\n",
    ),
    Mutation(
        "failed test run again each time where its whole group comes and each test of it twice at once (open item 28)",
        "plugin.py",
        "        if after is not None and (test, after) == self._last_pair:\n"
        "            return\n"
        "        if test != self._last_pair[1] or id(item) in self._row:\n"
        "            self._came.update(self._row.values())\n"
        "            self._row = {}\n",
        "        if test != self._last_pair[1] or id(item) in self._row:\n"
        "            self._came.update(self._row.values())\n"
        "            self._row = {}\n"
        "        if after is not None and (test, after) == self._last_pair:\n"
        "            return\n",
    ),
    Mutation(
        "failed test that a plugin runs again at once taken for one that comes with its group, whose next test it still names (open item 28)",
        "plugin.py",
        "        if after is not None and (test, after) == self._last_pair:\n"
        "            return\n",
        "",
    ),
    Mutation(
        "failed test that comes by itself right after its group, whose last one it is, taken for one that is run again at once (open item 28)",
        "plugin.py",
        "        if after is not None and (test, after) == self._last_pair:\n",
        "        if (test, after) == self._last_pair:\n",
    ),
    Mutation(
        "test that names the same next one as another test before it taken for that one, which a plugin runs again at once (open item 28)",
        "plugin.py",
        "        if after is not None and (test, after) == self._last_pair:\n",
        "        if after is not None and after == self._last_pair[1]:\n",
    ),
    Mutation(
        "failed test taken for one that comes once more with its group after others of it that come for the first time (open item 28)",
        "plugin.py",
        "        self._row[id(item)] = test\n",
        "        self._row[id(item)] = test\n"
        "        self._came.add(test)\n",
    ),
    Mutation(
        "failed test taken for one that comes once more with its group where others of it come for the first time (open item 28)",
        "plugin.py",
        "            self._came.issuperset(tests)\n"
        "            and set(",
        "            set(",
    ),
    Mutation(
        "failed test taken for one that comes once more with its group where one of it that comes later has not come before (open item 28)",
        "plugin.py",
        "self._came.issuperset(tests)\n",
        "self._came.issuperset(before + follower)\n",
    ),
    Mutation(
        "failed test taken for one that comes once more with its group after the first test of it, which comes for the first time (open item 28)",
        "plugin.py",
        "self._came.issuperset(tests)\n",
        "self._came.issuperset(tests[1:])\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where none of those before it comes (open item 28)",
        "plugin.py",
        "            and set(self._row.values()).issuperset(before)\n",
        "",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where of those before it only the last one comes (open item 28)",
        "plugin.py",
        "set(self._row.values()).issuperset(before)\n",
        "set(self._row.values()).issuperset(before[-1:])\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where of those before it only the first one comes (open item 28)",
        "plugin.py",
        "set(self._row.values()).issuperset(before)\n",
        "set(self._row.values()).issuperset(before[:1])\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where others come before it in place of one of the group (open item 28)",
        "plugin.py",
        "set(self._row.values()).issuperset(before)\n",
        "len(self._row) >= len(before)\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where the next one is of the group but does not follow it there (open item 28)",
        "plugin.py",
        "follower in ([], [after])\n",
        "(not follower or after in tests[place + 1:])\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where the one that follows it there is not the next one (open item 28)",
        "plugin.py",
        "            and follower in ([], [after])\n",
        "",
    ),
    Mutation(
        "failed test that is the last of its group never taken for one that comes with it (open item 28)",
        "plugin.py",
        "follower in ([], [after])\n",
        "follower == [after]\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where a plugin runs all tests with a failed report once more (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where only a test of it that does not come has no failed report (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "            and not self._had_failure.issuperset(tests)\n",
    ),
    Mutation(
        "failed test not taken for one that comes with its whole group where another one of it has a failed report (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "            and self._had_failure.isdisjoint(before + follower)\n",
    ),
    Mutation(
        "failed test that is the first of its group never taken for one that comes with it (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "            and not self._had_failure.issuperset(before)\n",
    ),
    Mutation(
        "failed test not taken for one that comes with its whole group where only one before it has no failed report (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "            and not self._had_failure.issuperset(follower)\n",
    ),
    Mutation(
        "failed test not taken for one that comes with its whole group where the one right before it alone has a failed report (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "            and not self._had_failure.issuperset(before[-1:] + follower)\n",
    ),
    Mutation(
        "failed test not taken for one that comes with its whole group where of those before it the first one alone has a failed report (open item 28)",
        "plugin.py",
        "            and not self._had_failure.issuperset(before + follower)\n",
        "            and not self._had_failure.issuperset(before[:1] + follower)\n",
    ),
    Mutation(
        "failed test run again each time where its whole group comes in an order that is not that of the names of its tests (open item 28)",
        "plugin.py",
        "        tests = [other for other in groups if groups[other] == groups[test]]\n",
        "        tests = sorted(other for other in groups if groups[other] == groups[test])\n",
    ),
    Mutation(
        "failed test run again each time where its whole group comes and another wave has a group of the same name (open item 28)",
        "plugin.py",
        "if groups[other] == groups[test]]\n",
        "if groups[other].key == groups[test].key]\n",
    ),
    Mutation(
        "failed test run again each time where its whole group comes and its wave has a group of another kind with the same key (open item 28)",
        "plugin.py",
        "if groups[other] == groups[test]]\n",
        "if (groups[other].wave, groups[other].key) == (groups[test].wave, groups[test].key)]\n",
    ),
    Mutation(
        "failed test run again each time where its whole group comes and its wave has another group (open item 28)",
        "plugin.py",
        "if groups[other] == groups[test]]\n",
        "if groups[other].wave == groups[test].wave]\n",
    ),
    Mutation(
        "next test that a plugin names asked for its node id where it is no test (open item 28)",
        "plugin.py",
        "self._test_of(nextitem) if isinstance(nextitem, pytest.Item) else None\n",
        "self._test_of(nextitem) if nextitem is not None else None\n",
    ),
    Mutation(
        "next test that is no function, such as a doctest, taken for none, so that a failed one before it runs with its whole group (open item 28)",
        "plugin.py",
        "self._test_of(nextitem) if isinstance(nextitem, pytest.Item) else None\n",
        "self._test_of(nextitem) if isinstance(nextitem, pytest.Function) else None\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group only where the next test has the node id under which it was classified (open item 28)",
        "plugin.py",
        "self._test_of(nextitem) if isinstance(nextitem, pytest.Item) else None\n",
        "nextitem.nodeid if isinstance(nextitem, pytest.Item) else None\n",
    ),
    Mutation(
        "tests that have come forgotten when the session collects once more, as at each new file of the runner of buildkite-test-collector (open item 28)",
        "plugin.py",
        "            self._begun = self._compared = False\n",
        "            self._begun = self._compared = False\n"
        "            self._came = set()\n",
    ),
    Mutation(
        "failed reports forgotten when the session collects once more, so that a test with one shows that a failed one comes with its group (open item 28)",
        "plugin.py",
        "            self._begun = self._compared = False\n",
        "            self._begun = self._compared = False\n"
        "            self._had_failure = set()\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where a test before it has a failed attempt that was taken back (open item 28)",
        "plugin.py",
        '            if report.failed or report.outcome == "rerun":\n',
        "            if report.failed:\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where the setup of a test before it failed and was run again (open item 28)",
        "plugin.py",
        '            if report.failed or report.outcome == "rerun":\n',
        '            if report.when != "setup" and (report.failed or report.outcome == "rerun"):\n',
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where the failed report of the next one has another node id (open item 28)",
        "plugin.py",
        "                self._had_failure.add(test)\n",
        "                self._had_failure.add(report.nodeid)\n",
    ),
    Mutation(
        "failed test taken for one that comes with its whole group where the next one was skipped, and the teardown of its module failed (open item 28)",
        "plugin.py",
        '            if report.failed or report.outcome == "rerun":\n',
        '            if itself and (report.failed or report.outcome == "rerun"):\n',
    ),
    Mutation(
        "turn of a test noted only after the tryfirst hooks, so that a failed test runs with its group where one of them runs each test itself, as that of pytest-forked (open item 28)",
        "plugin.py",
        "        self._run.take_turn(item, nextitem)\n"
        "        return self._run.leave_out(item, nextitem)\n",
        "        return self._run.leave_out(item, nextitem)\n"
        "\n"
        '    @pytest.hookimpl(specname="pytest_runtest_protocol")\n'
        "    def pytest_runtest_protocol_turn(self, item: pytest.Item, nextitem: pytest.Item | None) -> None:\n"
        "        self._run.take_turn(item, nextitem)\n",
    ),
    Mutation(
        "stop of a group reaches a failed test whose report has another node id where a plugin runs it once more (open item 28)",
        "plugin.py",
        "            itself = test == running and",
        "            itself = self.running is not None and self.running.nodeid == report.nodeid and",
    ),
    Mutation(
        "stop of a group goes by the node id that a test has when it starts, not by that under which it was classified (open item 28)",
        "plugin.py",
        "        group = self.classification.groups[test]\n        failed = ",
        "        group = self.classification.groups.get(item.nodeid, self.classification.groups[test])\n        failed = ",
    ),
    Mutation(
        "stop of a group does not reach a test that has passed where a plugin runs it once more (open item 28)",
        "plugin.py",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n"
        '            if itself and report.when == "call" and report.passed:\n'
        "                self._failures._failed.setdefault(id(self.running), {})[-1] = test\n",
    ),
    Mutation(
        "stop of a group does not reach a test while which a failed report of another comes (open item 28)",
        "plugin.py",
        "            itself = test == running and test not in self._skips\n",
        "            itself = self.running is not None and test not in self._skips\n",
    ),
    Mutation(
        "stop of a group does not reach a test that it has skipped and that failed then in the teardown of its module, where a plugin runs it once more (open item 28)",
        "plugin.py",
        "            itself = test == running and test not in self._skips\n",
        "            itself = test == running\n",
    ),
    Mutation(
        "stop of a group reaches a test that failed in its setup or its teardown where a plugin runs it once more (open item 28)",
        "plugin.py",
        "            itself = test == running and",
        '            itself = report.when == "call" and test == running and',
    ),
    Mutation(
        "failed test run once more although its wave has been blocked in the meantime (open item 28)",
        "plugin.py",
        "        if cause is not None:\n"
        '            self._skips[test] = {"kind": "blocked"',
        "        if cause is not None and self._failures.first(id(item)) is None:\n"
        '            self._skips[test] = {"kind": "blocked"',
    ),
    Mutation(
        "one stopped group stops the later groups of its process as well",
        "plugin.py",
        "        failed = self._failures.first(group) if group in self.classification.stops else None",
        "        failed = next((self._failures.first(other) for other in self.classification.stops if self._failures.first(other)), None)",
    ),
    Mutation(
        "reason of a stopped test does not name the failed test",
        "plugin.py",
        ' is stopped: {failed} failed")',
        ' is stopped")',
    ),
    Mutation(
        "reason of a stop calls every group a group, so a named or a file group reads as the module group (open item 23)",
        "plugin.py",
        'f"{title(group)} {group.key!r} is stopped',
        'f"group {group.key!r} is stopped',
    ),
    Mutation(
        "reports of a stopping group not counted for its wave",
        "plugin.py",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n",
        "            class Apart(Group):\n"
        "                wave = None  # equal to the group, which stops, but its failures count for no wave\n"
        "\n"
        "            group = self.classification.groups[test]\n"
        "            self._failures.add(Apart(*group) if group in self.classification.stops else group, test, report, id(self.running) if itself else None)\n",
    ),
    Mutation(
        "group that does not stop stopped by its first failure as well",
        "plugin.py",
        "        failed = self._failures.first(group) if group in self.classification.stops else None",
        "        failed = self._failures.first(group)",
    ),
    Mutation(
        "worker takes any report of a stopping group for its failure",
        "plugin.py",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n"
        "            if self.classification.groups[test] in self.classification.stops:\n"
        "                self._failures._failed.setdefault(self.classification.groups[test], {}).setdefault(0, test)\n",
    ),
    Mutation(
        'stop of a group: a report that a rerun plugin marks "rerun" taken for a failure of the group',
        "plugin.py",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n"
        '            if report.outcome == "rerun":\n'
        "                self._failures._failed.setdefault(self.classification.groups[test], {})[-1] = test\n",
    ),
    Mutation(
        "stop reaches a group of another kind with the same key, such as the file group of a module's check (open item 23)",
        "plugin.py",
        "        failed = self._failures.first(group) if group in self.classification.stops else None\n",
        "        alike = [other for other in self.classification.stops if (other.wave, other.key) == (group.wave, group.key)]\n"
        "        failed = next((test for test in map(self._failures.first, alike) if test is not None), None)\n",
    ),
    Mutation(
        "group that does not stop taken for one that does if a group of another kind with its key stops (open item 23)",
        "plugin.py",
        "        failed = self._failures.first(group) if group in self.classification.stops else None\n",
        "        failed = self._failures.first(group) if group[::2] in [other[::2] for other in self.classification.stops] else None\n",
    ),
    Mutation(
        "stop of a group does not reach another copy of the test that stopped it (--keep-duplicates)",
        "plugin.py",
        "        if failed is not None:\n",
        "        if failed is not None and failed != item.nodeid:\n",
    ),
    Mutation(
        "worker counts a failure for every group of the same wave and key, such as a named group that has the key of the module's (open item 23)",
        "plugin.py",
        "            self._failures.add(self.classification.groups[test], test, report, id(self.running) if itself else None)\n",
        "            group = self.classification.groups[test]\n"
        "            for other in set(self.classification.groups.values()):\n"
        "                if (other.wave, other.key) == (group.wave, group.key):\n"
        "                    self._failures.add(other, test, report, id(self.running) if itself else None)\n",
    ),
    Mutation(
        "worker notes the last failure of a stopping group, not the first",
        "plugin.py",
        "        failed = self._failures.first(group) if group in self.classification.stops else None",
        "        failures = self._failures._failed.get(group, {}) if group in self.classification.stops else {}\n"
        "        failed = next(reversed(failures.values()), None)",
    ),
    Mutation(
        "start of an attempt not noted by the process that runs the tests, so a rerun takes back the failures of an earlier copy (open item 28)",
        "plugin.py",
        "            self._failures.start(test)\n",
        "            pass\n",
    ),
    Mutation(
        "start of an attempt noted in a sequential run only, not in a worker (open item 28)",
        "plugin.py",
        "        if test is not None:\n"
        "            self._failures.start(test)\n",
        "        if test is not None and self.worker is None:\n"
        "            self._failures.start(test)\n",
    ),
    # plugin.py: the worker and the verdicts
    Mutation(
        "worker blocks by its own results, not by the verdicts",
        "plugin.py",
        "            else:\n                self._state = WaveState(",
        "            if True:\n                self._state = WaveState(",
    ),
    Mutation(
        "worker runs the tests of a blocked wave",
        "plugin.py",
        "            cause = verdict.blocked_by\n",
        "            cause = None\n",
    ),
    Mutation(
        "verdict read again for each test of its wave, also once a test has removed the channel",
        "plugin.py",
        "        if wave not in self._verdicts:\n",
        "        if True:\n",
    ),
    Mutation(
        "missing verdict kept, so that it is not looked for again",
        "plugin.py",
        "            if verdict is None:\n                return None\n            self._verdicts[wave] = verdict\n",
        "            self._verdicts[wave] = verdict\n",
    ),
    Mutation(
        "worker reads the verdict for the wave before",
        "plugin.py",
        "self._channel.read_verdict(self.classification.waves.index(wave))",
        "self._channel.read_verdict(max(self.classification.waves.index(wave) - 1, 0))",
    ),
    Mutation(
        "test that has a next item but no verdict runs",
        "plugin.py",
        "            if verdict is None:\n"
        '                message = f"wave {wave!r} has no verdict, so the test was not run (pytest-waves malfunction)"\n'
        "                pytest.fail(message, pytrace=False)\n"
        "            cause = verdict.blocked_by\n",
        "            cause = verdict.blocked_by if verdict is not None else None\n",
    ),
    Mutation(
        "test that has a next item but no verdict left out without a report",
        "plugin.py",
        "        if self.worker is not None and nextitem is None:\n",
        "        if self.worker is not None:\n",
    ),
    Mutation(
        "test released by the shutdown command without a verdict reported as an error",
        "plugin.py",
        "            if wave is not None and self._verdict(wave) is None:\n",
        "            if False:\n",
    ),
    Mutation(
        "controller not told of a test that a worker has left out",
        "plugin.py",
        "                item.config.workeroutput[_LEFT_OUT] = (self._test_of(item), _plain(wave))\n",
        "",
    ),
    Mutation(
        "wave of a test that a worker has left out told as the marker has it, which execnet cannot send where it is a member of an enum",
        "plugin.py",
        "(self._test_of(item), _plain(wave))",
        "(self._test_of(item), wave)",
    ),
    Mutation(
        "test that a worker has left out told by the node id that it has by then",
        "plugin.py",
        "(self._test_of(item), _plain(wave))",
        "(item.nodeid, _plain(wave))",
    ),
    Mutation(
        "test released by the shutdown command left out after other runtest hooks (runtest_protocol without tryfirst)",
        "plugin.py",
        "        return self._run.leave_out(item, nextitem)\n",
        "\n"
        '    @pytest.hookimpl(specname="pytest_runtest_protocol")\n'
        "    def pytest_runtest_protocol_leave_out(self, item: pytest.Item, nextitem: pytest.Item | None) -> bool | None:\n"
        "        return self._run.leave_out(item, nextitem)\n",
    ),
    Mutation(
        "tests sorted by wave only, groups not kept together",
        "plugin.py",
        "        return wave_index[group.wave], first[group]",
        "        return wave_index[group.wave], 0",
    ),
    Mutation(
        "group stands where its last test stood",
        "plugin.py",
        "        first.setdefault(classification.groups[item.nodeid], position)",
        "        first[classification.groups[item.nodeid]] = position",
    ),
    Mutation(
        "tests of a group put in the order of their node ids, not in the order pytest gave them",
        "plugin.py",
        "        return wave_index[group.wave], first[group]\n",
        "        return wave_index[group.wave], first[group], item.nodeid\n",
    ),
    Mutation(
        "worker does not put its tests in order (the ordering only in a sequential run)",
        "plugin.py",
        "            _put_in_order(session.items, self.classification)\n",
        "            if self.worker is None:\n"
        "                _put_in_order(session.items, self.classification)\n",
    ),
    Mutation(
        "tests that a hook sets as a sequence that cannot be sorted not put in a list, so that the run ends with an internal error",
        "plugin.py",
        "                session.items = list(session.items)\n",
        "                pass\n",
    ),
    Mutation(
        "tests that a hook sets as a sequence of its own that can be sorted put in a list, which has nothing else that the hook keeps in it",
        "plugin.py",
        '            if not hasattr(session.items, "sort"):  #',
        "            if not isinstance(session.items, list):  #",
    ),
    Mutation(
        "only a tuple of tests that a hook sets put in a list, so that another sequence that cannot be sorted ends the run with an internal error",
        "plugin.py",
        '            if not hasattr(session.items, "sort"):  #',
        "            if isinstance(session.items, tuple):  #",
    ),
    Mutation(
        "tests that a hook sets as a sequence of its own put in another object of its class, which has nothing else that the hook keeps in it",
        "plugin.py",
        "            _put_in_order(session.items, self.classification)\n",
        "            session.items = type(session.items)(session.items)\n"
        "            _put_in_order(session.items, self.classification)\n",
    ),
    # plugin.py: the report attribute (open item 19)
    Mutation(
        "skip of a blocked test not noted, so its setup report carries no skip",
        "plugin.py",
        '            self._skips[test] = {"kind": "blocked", "cause": _place(cause, None, None)}\n',
        "",
    ),
    Mutation(
        "cause of a block is the wave of the test, not the wave that caused the block",
        "plugin.py",
        '{"kind": "blocked", "cause": _place(cause, None, None)}',
        '{"kind": "blocked", "cause": _place(wave, None, None)}',
    ),
    Mutation(
        "block noted as a stop",
        "plugin.py",
        '{"kind": "blocked", "cause"',
        '{"kind": "stopped", "cause"',
    ),
    Mutation(
        "skip of a test that the stop of its group skips not noted, so its setup report carries no skip",
        "plugin.py",
        '            self._skips[test] = {"kind": "stopped", "cause": _place(group.wave, group, failed)}\n',
        "",
    ),
    Mutation(
        "skip by a stop names the last failure of the group in the attribute, and the first in its reason",
        "plugin.py",
        '{"kind": "stopped", "cause": _place(group.wave, group, failed)}',
        '{"kind": "stopped", "cause": _place(group.wave, group, [*self._failures._failed[group].values()][-1])}',
    ),
    Mutation(
        "stop noted as a block",
        "plugin.py",
        '{"kind": "stopped", "cause"',
        '{"kind": "blocked", "cause"',
    ),
    Mutation(
        "cause of a stop names the skipped test, not the first failed test",
        "plugin.py",
        "_place(group.wave, group, failed)",
        "_place(group.wave, group, item.nodeid)",
    ),
    Mutation(
        "cause of a stop without its group",
        "plugin.py",
        "_place(group.wave, group, failed)",
        "_place(group.wave, None, failed)",
    ),
    Mutation(
        "plain wrappers registered before the plugin resume before the attribute is set (makereport wrapper without trylast)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n    def pytest_runtest_makereport",
        "    @pytest.hookimpl(wrapper=True)\n    def pytest_runtest_makereport",
    ),
    Mutation(
        "reports of the tests carry no attribute",
        "plugin.py",
        "            report.waves = _attribute(self.classification.groups[test], skip)\n",
        "            pass\n",
    ),
    Mutation(
        "skip on every report of a skipped test, not only on its setup report",
        "plugin.py",
        '            skip = deepcopy(self._skips.get(test)) if report.when == "setup" else None\n',
        "            skip = deepcopy(self._skips.get(test))\n",
    ),
    Mutation(
        "attribute put on every report of a run that pytest-waves leaves alone, with the value None",
        "plugin.py",
        "        if test is not None:\n"
        '            skip = deepcopy(self._skips.get(test)) if report.when == "setup" else None\n'
        "            report.waves = _attribute(self.classification.groups[test], skip)\n",
        "        if test is None:\n"
        "            report.waves = None\n"
        "        else:\n"
        '            skip = deepcopy(self._skips.get(test)) if report.when == "setup" else None\n'
        "            report.waves = _attribute(self.classification.groups[test], skip)\n",
    ),
    Mutation(
        "changes after the collection: a test whose wave is not known no error before the first test (open item 28)",
        "plugin.py",
        "        for item, test in notes:\n"
        "            if test not in groups or not begun and item.nodeid not in groups:\n"
        "                self._end(unknown(item.nodeid), config)\n",
        "        for item, test in notes:\n"
        "            if test not in groups or not begun and item.nodeid not in groups:\n"
        "                return\n",
    ),
    Mutation(
        "changes after the collection: the error names the last test whose wave is not known, not the first (open item 28)",
        "plugin.py",
        "        for item, test in notes:\n"
        "            if test not in groups or",
        "        for item, test in reversed(notes):\n"
        "            if test not in groups or",
    ),
    Mutation(
        "changes after the collection: a test that is not in a place of its group no error (open item 28)",
        "plugin.py",
        "            self._end(moved(misplaced(self._orders[-1])), config)\n",
        "            pass\n",
    ),
    Mutation(
        "changes after the collection: the node id of a test of another group no error for a test that stands in a place of its own (open item 28)",
        "plugin.py",
        "if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:",
        "if groups[test] not in rest:",
    ),
    Mutation(
        "changes after the collection: the places of a group take any number of its tests (open item 28)",
        "plugin.py",
        "            for item, test in notes:\n"
        '                if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:  # "in" goes on there\n'
        "                    return item.nodeid\n",
        "            last = None\n"
        "            for item, test in notes:\n"
        "                if not begun and groups[item.nodeid] != groups[test] or groups[test] != last and groups[test] not in rest:\n"
        "                    return item.nodeid\n"
        "                last = groups[test]\n",
    ),
    Mutation(
        "changes after the collection: the error for a place names the last test that is not in one of its group (open item 28)",
        "plugin.py",
        '                if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:  # "in" goes on there\n'
        "                    return item.nodeid\n"
        "            return None\n",
        "                if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:\n"
        "                    last = item.nodeid\n"
        "            return locals().get('last')\n",
    ),
    Mutation(
        "changes after the collection: only the node ids compared, not the order of the groups (open item 28)",
        "plugin.py",
        "if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:",
        "if not begun and groups[item.nodeid] != groups[test]:",
    ),
    Mutation(
        "changes after the collection: the waves compared, and not the groups in them (open item 28)",
        "plugin.py",
        "or groups[test] not in rest:",
        "or not any(groups[test].wave == group.wave for group in rest):",
    ),
    Mutation(
        "changes after the collection: the groups compared place by place, so that a test that is gone is an error (open item 28)",
        "plugin.py",
        "or groups[test] not in rest:",
        "or groups[test] != next(rest, None):",
    ),
    Mutation(
        "changes after the collection: a test that changes its place inside its group an error (open item 28)",
        "plugin.py",
        "            rest = iter(order)\n"
        "            for item, test in notes:\n",
        "            rest = iter(order)\n"
        "            places = iter([test for _, test in self._tests.values()])\n"
        "            for item, test in notes:\n"
        "                if test not in places:\n"
        "                    return item.nodeid\n",
    ),
    Mutation(
        "changes after the collection: the node id of another test of its own group an error (open item 28)",
        "plugin.py",
        "not begun and groups[item.nodeid] != groups[test]",
        "not begun and item.nodeid != test",
    ),
    Mutation(
        "changes after the collection: the error for a place before that for a wave that is not known, so that one that was moved hides one whose wave is not known (open item 28)",
        "plugin.py",
        "        for item, test in notes:\n"
        "            if test not in groups or not begun and item.nodeid not in groups:\n"
        "                self._end(unknown(item.nodeid), config)\n"
        "\n"
        "        def misplaced(order: list[Group]) -> str | None:\n"
        "            rest = iter(order)\n"
        "            for item, test in notes:\n"
        '                if not begun and groups[item.nodeid] != groups[test] or groups[test] not in rest:  # "in" goes on there\n'
        "                    return item.nodeid\n"
        "            return None\n"
        "\n"
        "        if all(map(misplaced, reversed(self._orders))):\n"
        "            self._end(moved(misplaced(self._orders[-1])), config)\n",
        "        def misplaced(order: list[Group]) -> str | None:\n"
        "            rest = iter(order)\n"
        "            for item, test in notes:\n"
        "                if test in groups and (not begun and groups.get(item.nodeid, groups[test]) != groups[test] or groups[test] not in rest):\n"
        "                    return item.nodeid\n"
        "            return None\n"
        "\n"
        "        if all(map(misplaced, reversed(self._orders))):\n"
        "            self._end(moved(misplaced(self._orders[-1])), config)\n"
        "        for item, test in notes:\n"
        "            if test not in groups or not begun and item.nodeid not in groups:\n"
        "                self._end(unknown(item.nodeid), config)\n",
    ),
    Mutation(
        "changes after the collection: a new test in the place of another has a place wherever it stands, also in one of another group (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n"
        "            self._end(moved(misplaced(self._orders[-1])), config)\n"
        "        self._tests.update((id(note[0]), note) for note in notes)  # one that a hook put in the place of another has none yet\n",
        "        new = [note for note in notes if id(note[0]) not in self._tests]\n"
        '        self._put = [*getattr(self, "_put", []), *new]\n'
        "        notes = [note for note in notes if note not in self._put]\n"
        "        if all(map(misplaced, reversed(self._orders))):\n"
        "            self._end(moved(misplaced(self._orders[-1])), config)\n"
        "        self._tests.update((id(note[0]), note) for note in [*notes, *new])\n",
    ),
    Mutation(
        "changes after the collection: of three collections of the session only the orders of the first and of the last count (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        if all(map(misplaced, [self._orders[-1], self._orders[0]])):\n",
    ),
    Mutation(
        "changes after the collection: copies of the tests of an earlier collection the error, also in the order of that one (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        known = all(id(item) in self._tests for item in items)\n"
        "        if misplaced(self._orders[-1]) and (not known or all(map(misplaced, self._orders))):\n",
    ),
    Mutation(
        "changes after the collection: the tests of the last collection of the session the error in the order of an earlier one (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        last = not begun and {*map(id, items)} <= {*[*self._tests][-len(self._orders[-1]):]}\n"
        "        if misplaced(self._orders[-1]) and (last or all(map(misplaced, self._orders))):\n",
    ),
    Mutation(
        "changes after the collection: one test too many no error where the session has collected the same tests twice (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        twice = [group for group in self._orders[-1] for _ in range(self._orders.count(self._orders[-1]))]\n"
        "        if all(map(misplaced, [twice, *self._orders])):\n",
    ),
    Mutation(
        "changes after the collection: the tests compared where nothing is classified, in a run that is left alone and in the controller, so that the run ends with an internal error (open item 28)",
        "plugin.py",
        "        if self.classification is None:\n"
        "            return\n"
        "        groups = self.classification.groups\n",
        "        groups = self.classification.groups\n",
    ),
    Mutation(
        "changes after the collection: the node ids not compared when the run loop begins (open item 28)",
        "plugin.py",
        "run.compare(session.items, config)",
        "run.compare(session.items, config, begun=True)",
    ),
    Mutation(
        "changes after the collection: another node id an error also when the first test starts (open item 28)",
        "plugin.py",
        "if test not in groups or not begun and item.nodeid not in groups:",
        "if test not in groups or item.nodeid not in groups:",
    ),
    Mutation(
        "changes after the collection: the node id of a test of another group an error also when the first test starts (open item 28)",
        "plugin.py",
        "if not begun and groups[item.nodeid] != groups[test] or",
        "if groups.get(item.nodeid, groups[test]) != groups[test] or",
    ),
    Mutation(
        "changes after the collection: another test with the same node id not known by its object from the run loop on (open item 28)",
        "plugin.py",
        "        self._tests.update((id(note[0]), note) for note in notes)  # one that a hook put in the place of another has none yet\n",
        "",
    ),
    Mutation(
        "changes after the collection: another test with the same node id not known by its object from the start of the first test on (open item 28)",
        "plugin.py",
        "        self._tests.update((id(note[0]), note) for note in notes)  # one that a hook put in the place of another has none yet\n",
        "        self._tests.update((id(note[0]), note) for note in notes if not begun)  # one that a hook put in the place of another has none yet\n",
    ),
    Mutation(
        "changes after the collection: another test with the same node id an error when the first test starts (open item 28)",
        "plugin.py",
        "if test not in groups or not begun and item.nodeid not in groups:",
        "if test not in groups or (id(item) not in self._tests if begun else item.nodeid not in groups):",
    ),
    Mutation(
        "changes after the collection: the tests compared before the stop for collection errors (open item 28)",
        "plugin.py",
        "    in_worker = run is not None and run.worker is not None\n",
        "    in_worker = run is not None and run.worker is not None\n"
        "    if run is not None:\n"
        "        run.compare(session.items, config)\n",
    ),
    Mutation(
        "changes after the collection: a worker whose collection had errors compares its tests (open item 28)",
        "plugin.py",
        "    if session.testsfailed and (in_worker or not config.",
        "    if session.testsfailed and (not config.",
    ),
    Mutation(
        "changes after the collection: the tests not compared when the run loop begins (open item 28)",
        "plugin.py",
        "    if run is not None:\n"
        "        run.compare(session.items, config)\n",
        "",
    ),
    Mutation(
        "changes after the collection: the tests compared when the run loop begins in one process only, not in a worker (open item 28)",
        "plugin.py",
        "    if run is not None:\n"
        "        run.compare(session.items, config)\n",
        "    if run is not None and not in_worker:\n"
        "        run.compare(session.items, config)\n",
    ),
    Mutation(
        "changes after the collection: the tests compared when the run loop begins in a worker only (open item 28)",
        "plugin.py",
        "    if run is not None:\n"
        "        run.compare(session.items, config)\n",
        "    if in_worker:\n"
        "        run.compare(session.items, config)\n",
    ),
    Mutation(
        "changes after the collection: the node ids compared before the wrappers and the tryfirst hooks of pytest_runtestloop (open item 28)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtestloop(self, session: pytest.Session) -> Generator[None, object, object]:\n"
        "        if not session.testsfailed:\n"
        "            self._run.compare(session.items, session.config)\n"
        "        return (yield)\n"
        "\n"
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator",
    ),
    Mutation(
        "changes after the collection: the tests not compared with --waves-plan (open item 28)",
        "plugin.py",
        "    if run is not None:\n"
        "        run.compare(session.items, config)\n",
        '    if run is not None and not config.getoption("waves_plan"):\n'
        "        run.compare(session.items, config)\n",
    ),
    Mutation(
        "changes after the collection: the tests not compared with --collect-only (open item 28)",
        "plugin.py",
        "    if run is not None:\n"
        "        run.compare(session.items, config)\n",
        '    if run is not None and not config.getoption("collectonly"):\n'
        "        run.compare(session.items, config)\n",
    ),
    Mutation(
        "changes after the collection: only the tests of the first collection of a session compared when the first of them starts (open item 28)",
        "plugin.py",
        "            self._begun = self._compared = False\n",
        "            self._begun = False\n",
    ),
    Mutation(
        "changes after the collection: node ids compared only in the first run loop of a session, not in the first one after a later collection (open item 28)",
        "plugin.py",
        "            self._begun = self._compared = False\n",
        "            self._compared = False\n",
    ),
    Mutation(
        "changes after the collection: node ids compared again where a plugin begins the run loop once more, so that one that changed while the tests ran ends the run (open item 28)",
        "plugin.py",
        "        begun = begun or self._begun  # a plugin can begin the run loop once more\n",
        "",
    ),
    Mutation(
        "changes after the collection: a test that a plugin starts before the run loop taken for its begin, so that a node id that a hook changes then is no error (open item 28)",
        "plugin.py",
        "        if not begun:\n"
        "            self._begun = True\n",
        "        self._begun = True\n",
    ),
    Mutation(
        "changes after the collection: the tests not compared once more when the first one starts (open item 28)",
        "plugin.py",
        "        if not self._compared:\n",
        "        if False:\n",
    ),
    Mutation(
        "changes after the collection: the tests compared once more in a sequential run only, not in a worker (open item 28)",
        "plugin.py",
        "        if not self._compared:\n",
        "        if not self._compared and self.worker is None:\n",
    ),
    Mutation(
        "changes after the collection: the tests compared once more in a worker only (open item 28)",
        "plugin.py",
        "        if not self._compared:\n",
        "        if not self._compared and self.worker is not None:\n",
    ),
    Mutation(
        "changes after the collection: the tests compared once more only after the other wrappers of pytest_runtest_protocol (open item 28)",
        "plugin.py",
        "        if not self._compared:\n"
        "            self.compare(item.session.items, item.config, begun=True)\n"
        "            self._compared = True\n"
        "        if self._test_of(item) is not None:\n"
        "            self._tests[id(item)] = self._note(item)\n"
        "\n"
        "    def start(self, item: pytest.Item) -> None:\n",
        "        if self._test_of(item) is not None:\n"
        "            self._tests[id(item)] = self._note(item)\n"
        "\n"
        "    def start(self, item: pytest.Item) -> None:\n"
        "        if not self._compared:\n"
        "            self.compare(item.session.items, item.config, begun=True)\n"
        "            self._compared = True\n"
        "        self._start(item)\n"
        "\n"
        "    def _start(self, item: pytest.Item) -> None:\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that starts before the waves before its own are over no error (open item 28)",
        "plugin.py",
        "                    raise out_of_order(nodeid, wave, self._wave(left), late=False)\n",
        "                    pass\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that starts once one of a later wave has started no error (open item 28)",
        "plugin.py",
        "            raise out_of_order(nodeid, wave, waves[self._latest], late=True)\n",
        "            return\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of the wave that is not over an error as well (open item 28)",
        "plugin.py",
        "            for left in (*self._started, *map(self._test_of, self._ordered.items)):\n"
        "                if left not in self._over and waves.index(self._wave(left)) < place:\n",
        "            before = True\n"
        "            for left in (*self._started, *map(self._test_of, self._ordered.items)):\n"
        "                before = before and left != test\n"
        "                if left not in self._over and waves.index(self._wave(left)) < place + before:\n",
    ),
    Mutation(
        "an order of a plugin's own: only the first test that has not run looked at, so that a hook can move the others while the tests run (open item 28)",
        "plugin.py",
        "                if left not in self._over and waves.index(self._wave(left)) < place:\n"
        "                    raise out_of_order(nodeid, wave, self._wave(left), late=False)\n",
        "                if left not in self._over:\n"
        "                    if waves.index(self._wave(left)) < place:\n"
        "                        raise out_of_order(nodeid, wave, self._wave(left), late=False)\n"
        "                    break\n",
    ),
    Mutation(
        "an order of a plugin's own: no error once a test of an earlier wave has failed (open item 28)",
        "plugin.py",
        "        if self._ordered is None or test in self._over:\n",
        "        if self._ordered is None or test in self._over or self._state.blocked_by(self._wave(test)) is not None:\n",
    ),
    Mutation(
        "an order of a plugin's own: a wave in waves_continue_on_failure not waited for (open item 28)",
        "plugin.py",
        "                if left not in self._over and waves.index(self._wave(left)) < place:\n",
        "                goes_on = self.classification.continue_on_failure\n"
        "                if left not in self._over and waves.index(self._wave(left)) < place and self._wave(left) not in goes_on:\n",
    ),
    Mutation(
        "an order of a plugin's own: a worker of a parallel run waits for the tests that other workers run (open item 28)",
        "plugin.py",
        "            self._ordered = session if self.worker is None and self._collects else None\n",
        "            self._ordered = session if self._collects else None\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that has run an error when it runs once more after one of a later wave has started (open item 28)",
        "plugin.py",
        "        if self._ordered is None or test in self._over:\n",
        "        if self._ordered is None:\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a hook has taken out of the run waited for (open item 28)",
        "plugin.py",
        "            for left in (*self._started, *map(self._test_of, self._ordered.items)):\n",
        "            for left in [test for _, test in [*self._tests.values()][-len(self._orders[-1]) :]]:\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that is under way not waited for once a hook has taken it out of the run (open item 28)",
        "plugin.py",
        "            for left in (*self._started, *map(self._test_of, self._ordered.items)):\n",
        "            for left in map(self._test_of, self._ordered.items):\n",
    ),
    Mutation(
        "an order of a plugin's own: a test in pytest_runtest_protocol not waited for once a hook has taken it out of the run (open item 28)",
        "plugin.py",
        "        self._started[test] = None\n",
        "        if test != self._current():\n"
        "            self._started[test] = None\n",
    ),
    Mutation(
        "an order of a plugin's own: the tests of the earlier waves looked at at the start of every test, not only at that of the first one of a wave (open item 28)",
        "plugin.py",
        "        if place > self._latest:\n",
        "        if place >= self._latest:\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a hook adds while the tests run ends the run with an internal error when the next wave begins (open item 28)",
        "plugin.py",
        "        self._over: set[str | None] = {None}\n",
        "        self._over: set[str | None] = set()\n",
    ),
    Mutation(
        "an order of a plugin's own: not looked at in a later collection of the run (open item 28)",
        "plugin.py",
        "            self._ordered = session if self.worker is None and self._collects else None\n",
        "            self._ordered = session if self.worker is None and self._collects and not self._orders else None\n",
    ),
    Mutation(
        "an order of a plugin's own: the last wave that has begun kept when the tests of the run are collected anew (open item 28)",
        "plugin.py",
        "            self._latest = 0\n",
        "",
    ),
    Mutation(
        "an order of a plugin's own: what a plugin has the session collect while the tests run looked at as well (open item 28)",
        "plugin.py",
        "            self._ordered = session if self.worker is None and self._collects else None\n",
        "            self._ordered = session if self.worker is None else None\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports a result of its own never over (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n"
        "                self._over.add(test)\n",
        "",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports only a setup that did not pass never over (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n",
        "            if test != running and report.when == \"call\":\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports only the teardown never over (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n",
        "            if test != running and (report.when == \"call\" or report.when == \"setup\" and not report.passed):\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports only a setup that failed never over (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n",
        "            if test != running and (report.when != \"setup\" or report.skipped):\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports only a skip never over (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n",
        "            if test != running and (report.when != \"setup\" or report.failed):\n",
    ),
    Mutation(
        "an order of a plugin's own: a test over once a plugin reports that its setup passed (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n",
        "            if test != running:\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports a result while another one is in pytest_runtest_protocol never over (open item 28)",
        "plugin.py",
        "            if test != running and (report.when != \"setup\" or not report.passed):\n",
        "            if running is None and (report.when != \"setup\" or not report.passed):\n",
    ),
    Mutation(
        "an order of a plugin's own: a test over before the report of its teardown (open item 28)",
        "plugin.py",
        "                self._in_order(item.nodeid, test)\n",
        "                self._in_order(item.nodeid, test)\n"
        '        if report.when == "call":\n'
        "            self._over.add(test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test over only with its protocol, also where a plugin runs the next one before that is over (open item 28)",
        "plugin.py",
        '        if report.when == "teardown":\n'
        "            self._over.add(test)\n"
        "        elif",
        '        if report.when == "teardown":\n'
        "            if test != self._current():\n"
        "                self._over.add(test)\n"
        "        elif",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol over only once a report of it is logged (open item 28)",
        "plugin.py",
        "        if report.when == \"teardown\":\n"
        "            self._over.add(test)\n",
        "        if report.when == \"teardown\":\n"
        "            if test == self._current():\n"
        "                self._over.add(test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test over only with its protocol when its teardown fails, also where a plugin runs the next one before that is over (open item 28)",
        "plugin.py",
        "        if report.when == \"teardown\":\n"
        "            self._over.add(test)\n",
        "        if report.when == \"teardown\":\n"
        "            if report.passed:\n"
        "                self._over.add(test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that pytest-waves has skipped counts as over only with its protocol, also where a plugin runs the next one before that is over (open item 28)",
        "plugin.py",
        '        if report.when == "teardown":\n'
        "            self._over.add(test)\n",
        '        if report.when == "teardown":\n'
        "            if test not in self._skips:\n"
        "                self._over.add(test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without a report of pytest never over (open item 28)",
        "plugin.py",
        "            run.finish(item)\n",
        "",
    ),
    Mutation(
        "an order of a plugin's own: a test over at its start, so that one of the next wave can run inside it (open item 28)",
        "plugin.py",
        "        self._started[test] = None\n",
        "        self._over.add(test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol not looked at (open item 28)",
        "plugin.py",
        "                self._in_order(item.nodeid, test)\n",
        "                pass\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol looked at only where pytest makes the report of its setup (open item 28)",
        "plugin.py",
        '            if report.when != "setup" or not skipped:\n',
        '            if report.when == "setup" and not skipped:\n',
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol looked at only when it has run (open item 28)",
        "plugin.py",
        '            if report.when != "setup" or not skipped:\n',
        '            if report.when == "call":\n',
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol taken for one that starts where it is skipped before anything of it runs (open item 28)",
        "plugin.py",
        "            skipped = report.skipped or call.excinfo and isinstance(call.excinfo.value, XFailed)\n",
        "            skipped = call.excinfo and isinstance(call.excinfo.value, XFailed)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol taken for one that starts where its mark xfail says not to run it (open item 28)",
        "plugin.py",
        "            skipped = report.skipped or call.excinfo and isinstance(call.excinfo.value, XFailed)\n",
        "            skipped = report.skipped\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol taken for one that starts where it is skipped once one of a later wave has started (open item 28)",
        "plugin.py",
        '            if report.when != "setup" or not skipped:\n',
        "            late = test is not None and self._ordered is not None and self.classification.waves.index(self._wave(test)) < self._latest\n"
        '            if report.when != "setup" or not skipped or late:\n',
    ),
    Mutation(
        "an order of a plugin's own: the exception of pytest.xfail looked up in the function that is there, which can be one of a plugin's own (open item 28)",
        "plugin.py",
        "            skipped = report.skipped or call.excinfo and isinstance(call.excinfo.value, XFailed)\n",
        "            skipped = report.skipped or call.excinfo and isinstance(call.excinfo.value, pytest.xfail.Exception)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol taken for one that does not start where its setup fails (open item 28)",
        "plugin.py",
        '            if report.when != "setup" or not skipped:\n',
        '            if report.when != "setup" or report.passed:\n',
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol looked at only until one of a later wave has started (open item 28)",
        "plugin.py",
        "                self._in_order(item.nodeid, test)\n",
        "                if self._ordered is None or self.classification.waves.index(self._wave(test)) >= self._latest:\n"
        "                    self._in_order(item.nodeid, test)\n",
    ),
    Mutation(
        "an order of a plugin's own: the error for a test that a plugin runs without pytest_runtest_protocol names the node id under which it was classified (open item 28)",
        "plugin.py",
        "                self._in_order(item.nodeid, test)\n",
        "                self._in_order(test, test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin runs the body alone not looked at where that is skipped (open item 28)",
        "plugin.py",
        '            if report.when != "setup" or not skipped:\n',
        "            if not skipped:\n",
    ),
    Mutation(
        "an order of a plugin's own: a test of which a plugin reports a result of its own taken for one that starts (open item 28)",
        "plugin.py",
        "            running = self._current()\n",
        "            running = self._current()\n"
        "            if running is None and not report.skipped:\n"
        "                self._in_order(report.nodeid, test)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test whose start a hook logs taken for one that runs (open item 28)",
        "plugin.py",
        "            self._failures.start(test)\n",
        "            if self.running is None:\n"
        "                self._in_order(nodeid, test)\n"
        "            self._failures.start(test)\n",
    ),
    Mutation(
        "an order of a plugin's own: tests that a plugin runs inside an object that is no test not looked at (open item 28)",
        "plugin.py",
        "        elif test != self._current():\n",
        "        elif test != self._current() and (self.running is None or self._current() is not None):\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that a plugin runs without pytest_runtest_protocol inside that hook for another one not looked at (open item 28)",
        "plugin.py",
        "        elif test != self._current():\n",
        "        elif self._current() is None:\n",
    ),
    Mutation(
        "an order of a plugin's own: only the first early test of a wave the error where a plugin catches it (open item 28)",
        "plugin.py",
        "        if place > self._latest:\n"
        "            for left in",
        "        if place > self._latest:\n"
        "            self._latest = place\n"
        "            for left in",
    ),
    Mutation(
        "an order of a plugin's own: a test that has run an error when it runs once more after a later collection of the run (open item 28)",
        "plugin.py",
        "            self._started = {}\n"
        "            self._orders",
        "            self._started = {}\n"
        "            self._over = {None}\n"
        "            self._orders",
    ),
    Mutation(
        "an order of a plugin's own: a test that did not come to its end still waited for when the tests of the run are collected anew (open item 28)",
        "plugin.py",
        "            self._started = {}\n",
        "",
    ),
    Mutation(
        "an order of a plugin's own: the order still looked at once a plugin has had the session collect while the tests run (open item 28)",
        "plugin.py",
        "            self._ordered = session if self.worker is None and self._collects else None\n",
        "            self._ordered = session if self.worker is None and self._collects else self._ordered\n",
    ),
    Mutation(
        "an order of a plugin's own: not looked at in the run once a plugin has had the session collect before (open item 28)",
        "plugin.py",
        "            self._ordered = session if self.worker is None and self._collects else None\n",
        "            self._apart = getattr(self, \"_apart\", False) or not self._collects\n"
        "            self._ordered = session if self.worker is None and not self._apart else None\n",
    ),
    Mutation(
        "an order of a plugin's own: what a plugin has the session collect once a collection of the run has failed looked at as well (open item 28)",
        "plugin.py",
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collects = before\n",
        "        result = yield\n"
        "        self._collects = before\n"
        "        return result\n",
    ),
    Mutation(
        "an order of a plugin's own: what a tryfirst wrapper of pytest_collection has the session collect not looked at (open item 28)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_collection(self)",
        "    @pytest.hookimpl(wrapper=True)\n"
        "    def pytest_collection(self)",
    ),
    Mutation(
        "an order of a plugin's own: what a hook has the session collect once it has called pytest_collection inside that hook not looked at (open item 28)",
        "plugin.py",
        "            self._collects = before\n",
        "            self._collects = False\n",
    ),
    Mutation(
        "an order of a plugin's own: looked at only after the tryfirst hooks, so that one of them can run an early test (open item 28)",
        "plugin.py",
        "        self._run.start(item)\n"
        "        self._run.take_turn(item, nextitem)\n"
        "        return self._run.leave_out(item, nextitem)\n",
        "        if id(item) not in self._run._tests:\n"
        "            self._run.start(item)\n"
        "        self._run.take_turn(item, nextitem)\n"
        "        return self._run.leave_out(item, nextitem)\n"
        "\n"
        '    @pytest.hookimpl(specname="pytest_runtest_protocol")\n'
        "    def pytest_runtest_protocol_order(self, item: pytest.Item) -> None:\n"
        "        self._run.start(item)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that has another node id by now not waited for (open item 28)",
        "plugin.py",
        "            for left in (*self._started, *map(self._test_of, self._ordered.items)):\n",
        "            named = (item.nodeid if item.nodeid in self.classification.groups else None for item in self._ordered.items)\n"
        "            for left in (*self._started, *named):\n",
    ),
    Mutation(
        "an order of a plugin's own: a copy of a test that has run an error when it starts after a test of a later wave (open item 28)",
        "plugin.py",
        "        self._in_order(item.nodeid, self._test_of(item))\n",
        '        if item.__dict__.setdefault("_itself", item) is not item:\n'
        "            self._over.discard(self._test_of(item))\n"
        "        self._in_order(item.nodeid, self._test_of(item))\n",
    ),
    Mutation(
        "an order of a plugin's own: a test that was refused taken for one that has run, so that a plugin that catches the error runs it when it starts it once more (open item 28)",
        "plugin.py",
        "            result = yield\n"
        "            run.finish(item)\n"
        "            return result\n"
        "        finally:\n",
        "            return (yield)\n"
        "        finally:\n"
        "            run.finish(item)\n",
    ),
    Mutation(
        "an order of a plugin's own: a test whose protocol ends with an exception of a hook taken for one that has run (open item 28)",
        "plugin.py",
        "            run.finish(item)\n"
        "            return result\n"
        "        finally:\n",
        "            run.finish(item)\n"
        "            return result\n"
        "        except pytest.UsageError:\n"
        "            raise\n"
        "        except BaseException:\n"
        "            run.finish(item)\n"
        "            raise\n"
        "        finally:\n",
    ),
    Mutation(
        "an order of a plugin's own: the error names the wave of the test in place of the one that is not over (open item 28)",
        "plugin.py",
        "out_of_order(nodeid, wave, self._wave(left), late=False)",
        "out_of_order(nodeid, wave, wave, late=False)",
    ),
    Mutation(
        "an order of a plugin's own: the error names the node id under which the test was classified (open item 28)",
        "plugin.py",
        "        self._in_order(item.nodeid, self._test_of(item))\n",
        "        self._in_order(self._test_of(item), self._test_of(item))\n",
    ),
    Mutation(
        "an order of a plugin's own: the error names the wave of the test in place of the later one that has started (open item 28)",
        "plugin.py",
        "out_of_order(nodeid, wave, waves[self._latest], late=True)",
        "out_of_order(nodeid, wave, wave, late=True)",
    ),
    Mutation(
        "changes after the collection: the tests compared again at the start of each test (open item 28)",
        "plugin.py",
        "            self.compare(item.session.items, item.config, begun=True)\n"
        "            self._compared = True\n",
        "            self.compare(item.session.items, item.config, begun=True)\n",
    ),
    Mutation(
        "changes after the collection: the comparison at the first start counts as made when it has found something (open item 28)",
        "plugin.py",
        "            self.compare(item.session.items, item.config, begun=True)\n"
        "            self._compared = True\n",
        "            self._compared = True\n"
        "            self.compare(item.session.items, item.config, begun=True)\n",
    ),
    Mutation(
        "changes after the collection: a worker that finds something goes on with its tests (open item 28)",
        "plugin.py",
        "        if self.worker is not None:\n"
        "            config.workeroutput[_ERROR] = str(error)\n"
        "        raise error\n",
        "        if self.worker is not None:\n"
        "            config.workeroutput[_ERROR] = str(error)\n"
        "        else:\n"
        "            raise error\n",
    ),
    Mutation(
        "changes after the collection: a worker does not hand the error to the controller, which pytest-xdist 3.8.0 does not do by itself (open item 28)",
        "plugin.py",
        "        if self.worker is not None:\n"
        "            config.workeroutput[_ERROR] = str(error)\n",
        "",
    ),
    Mutation(
        "changes after the collection: the controller does not end the run with the error of a worker, which pytest-xdist 3.8.0 does not do by itself (open item 28)",
        "plugin.py",
        '        if _ERROR in getattr(node, "workeroutput", {}):',
        "        if False:",
    ),
    Mutation(
        "changes after the collection: the error looked for in the output of a worker that has crashed, which has none, so that the run ends with an internal error (open item 28)",
        "plugin.py",
        'getattr(node, "workeroutput", {})',
        "node.workeroutput",
    ),
    Mutation(
        "node ids that change: the tests not known by their objects from the end of the collection on (open item 28)",
        "plugin.py",
        "            self._tests.update((id(item), (item, item.nodeid)) for item in session.items)\n",
        "",
    ),
    Mutation(
        "node ids that change: a test that is known not kept, so that another object that gets its place in the memory is taken for it (open item 28)",
        "plugin.py",
        "        self._tests.update((id(note[0]), note) for note in notes)  # one that a hook put in the place of another has none yet\n",
        "        self._tests.update((id(note[0]), (None, *note[1:])) for note in notes)  # one that a hook put in the place of another has none yet\n",
    ),
    Mutation(
        "node ids that change: a test known by an attribute of its own, which a copy of it has as well (open item 28)",
        "plugin.py",
        "        return self._tests.get(id(item)) or (item, item.nodeid)\n",
        "        note = self._tests.get(id(item)) or (item, item.nodeid)\n"
        '        return item.__dict__.setdefault("_waves_note", note)\n',
    ),
    Mutation(
        "node ids that change: a test that a hook puts in after the end of the collection unknown, also with the node id of one that was classified (open item 28)",
        "plugin.py",
        "self._tests.get(id(item)) or (item, item.nodeid)",
        "self._tests.get(id(item)) or (item, None)",
    ),
    Mutation(
        "node ids that change: a test that comes later not known by its object from its start on (open item 28)",
        "plugin.py",
        "        if self._test_of(item) is not None:\n"
        "            self._tests[id(item)] = self._note(item)\n",
        "        if self._test_of(item) is not None:\n"
        "            self._tests.setdefault(id(item), (item, None))\n",
    ),
    Mutation(
        "node ids that change: a parked test told by its node id (open item 28)",
        "plugin.py",
        "            wave = self._wave(self._test_of(item))\n",
        "            wave = self._wave(item.nodeid if self._test_of(item) and item.nodeid in self.classification.groups else None)\n",
    ),
    Mutation(
        "node ids that change: the stop of a group and the verdict of a wave looked up by the node id of the test (open item 28)",
        "plugin.py",
        "        test = self._test_of(item)\n"
        "        self._skips.pop(test, None)\n"
        "        wave = self._wave(test)\n",
        "        test = item.nodeid if self.classification is not None and item.nodeid in self.classification.groups else None\n"
        "        self._skips.pop(test, None)\n"
        "        wave = self._wave(test)\n",
    ),
    Mutation(
        "node ids that change: the attribute that of the test that the node id of the report names (open item 28)",
        "plugin.py",
        "        self._put_attribute(report, self._test_of(item))\n",
        "        named = self.classification is not None and report.nodeid in self.classification.groups\n"
        "        self._put_attribute(report, report.nodeid if named else None)\n",
    ),
    Mutation(
        "changes after the collection: a new test that comes later no error (open item 28)",
        "plugin.py",
        "        if id(item) not in self._tests:\n"
        "            self._end(unknown(item.nodeid), item.config)\n",
        "",
    ),
    Mutation(
        "changes after the collection: a new test that comes later an error in a sequential run only, not in a worker (open item 28)",
        "plugin.py",
        "        if id(item) not in self._tests:\n"
        "            self._end(unknown(item.nodeid), item.config)\n",
        "        if id(item) not in self._tests and self.worker is None:\n"
        "            self._end(unknown(item.nodeid), item.config)\n",
    ),
    Mutation(
        "changes after the collection: a new test that comes later an error in a worker only (open item 28)",
        "plugin.py",
        "        if id(item) not in self._tests:\n"
        "            self._end(unknown(item.nodeid), item.config)\n",
        "        if id(item) not in self._tests and self.worker is not None:\n"
        "            self._end(unknown(item.nodeid), item.config)\n",
    ),
    Mutation(
        "changes after the collection: a new test that a plugin runs inside another no error (open item 28)",
        "plugin.py",
        "        around, run.running = run.running, item\n"
        "        try:\n",
        "        around, run.running = run.running, item\n"
        "        if around is not None:\n"
        "            run._tests.setdefault(id(item), (item, item.nodeid))\n"
        "        try:\n",
    ),
    Mutation(
        "changes after the collection: an object of a plugin that enters the wrappers alone, as pytest-asyncio-concurrent does for the tests that it runs together, taken for a new test (open item 28)",
        "plugin.py",
        "        run.before(item)\n",
        "        run.before(item)\n"
        "        run.start(item)\n",
    ),
    Mutation(
        "changes after the collection: a new test run by the hook of a plugin that comes before the error (open item 28)",
        "plugin.py",
        '    @pytest.hookimpl(specname="pytest_runtest_protocol", tryfirst=True)\n'
        "    def pytest_runtest_protocol_start(",
        '    @pytest.hookimpl(specname="pytest_runtest_protocol")\n'
        "    def pytest_runtest_protocol_start(",
    ),
    Mutation(
        "changes after the collection: the tests of an earlier collection of the session an error (open item 28)",
        "classify.py",
        "groups={**earlier.groups, **self.groups}",
        "groups=self.groups",
    ),
    Mutation(
        "changes after the collection: the groups of the last collection of the session not stopped by their first failure (open item 28)",
        "classify.py",
        "stops=earlier.stops | self.stops",
        "stops=earlier.stops",
    ),
    Mutation(
        "changes after the collection: the groups of an earlier collection of the session no longer stopped by their first failure (open item 28)",
        "classify.py",
        "stops=earlier.stops | self.stops",
        "stops=self.stops",
    ),
    Mutation(
        "changes after the collection: the plan does not say which groups of an earlier collection of the session allow no partial selection (open item 28)",
        "classify.py",
        "wholes=earlier.wholes | self.wholes",
        "wholes=self.wholes",
    ),
    Mutation(
        "changes after the collection: the plan does not say which groups of the last collection of the session allow no partial selection (open item 28)",
        "classify.py",
        "wholes=earlier.wholes | self.wholes",
        "wholes=earlier.wholes",
    ),
    Mutation(
        "node ids that change: only the notes of the last collection kept, so that a test of an earlier one that has another node id since its run is an error when it runs once more (open item 28)",
        "plugin.py",
        "            self._tests.update((id(item), (item, item.nodeid)) for item in session.items)\n",
        "            self._tests = {id(item): (item, item.nodeid) for item in session.items}\n",
    ),
    Mutation(
        "changes after the collection: the failures of the tests of an earlier collection of the session forgotten, so that they block nothing in a later one (open item 28)",
        "plugin.py",
        "            self.classification = classification.with_earlier(self.classification)\n",
        "            self.classification = classification.with_earlier(self.classification)\n"
        "            self._failures = Failures()\n",
    ),
    Mutation(
        "changes after the collection: the verdicts of an earlier collection of the session kept, so that a later failure of an earlier wave blocks none of them (open item 28)",
        "plugin.py",
        "                self._state = WaveState(\n",
        "                self._state = self._state or WaveState(\n",
    ),
    Mutation(
        "changes after the collection: the first collection of the session says the group of a test that is in both, so that the run ends with the error (open item 28)",
        "classify.py",
        "groups={**earlier.groups, **self.groups}",
        "groups={**self.groups, **earlier.groups}",
    ),
    Mutation(
        "changes after the collection: the tests compared with the order of all collections of the session, one after the other, so that those of an earlier one have places as well (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        if misplaced([group for order in self._orders for group in order]):\n",
    ),
    Mutation(
        "changes after the collection: the tests compared with the order of the first collection of the session (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        if misplaced(self._orders[0]):\n",
    ),
    Mutation(
        "changes after the collection: the tests compared with the order of the last collection of the session alone, so that those of an earlier one that a hook puts back are an error (open item 28)",
        "plugin.py",
        "        if all(map(misplaced, reversed(self._orders))):\n",
        "        if misplaced(self._orders[-1]):\n",
    ),
    Mutation(
        "changes after the collection: the error for a place names the first test that is not in one in the order of the first collection of the session (open item 28)",
        "plugin.py",
        "            self._end(moved(misplaced(self._orders[-1])), config)\n",
        "            self._end(moved(misplaced(self._orders[0])), config)\n",
    ),
    Mutation(
        "node ids that change: the hooks around the tests registered with the plugin, so that those of a conftest file below the root directory come before them (open item 28)",
        "plugin.py",
        "        self._around = _Around(self)\n",
        "        self._around = _Around(self)\n"
        "        config.pluginmanager.register(self._around)\n",
    ),
    Mutation(
        "node ids that change: the hooks around the tests registered at each end of a collection, so that a session that collects twice ends with an internal error (open item 28)",
        "plugin.py",
        "            if not session.config.pluginmanager.is_registered(self._around):  # a session can end its collection more than once\n",
        "            if True:\n",
    ),
    Mutation(
        "node ids that change: the outermost test taken for the one that runs where a plugin runs one inside another (open item 28)",
        "plugin.py",
        "        around, run.running = run.running, item\n",
        "        around, run.running = run.running, run.running or item\n",
    ),
    Mutation(
        "node ids that change: a start with the node id of another test taken for one of that test (open item 28)",
        "plugin.py",
        "        test = self._test(nodeid)\n",
        "        known = self.classification is not None and nodeid in self.classification.groups\n"
        "        test = nodeid if known else self._test(nodeid)\n",
    ),
    Mutation(
        "node ids that change: the hook around each test comes after those of the plugins (trylast) (open item 28)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator",
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n"
        "    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator",
    ),
    Mutation(
        "node ids that change: the hook around each test comes after the tryfirst ones (open item 28)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator",
        "    @pytest.hookimpl(wrapper=True)\n"
        "    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator",
    ),
    Mutation(
        "node ids that change: no test taken for running after one that ran inside it (open item 28)",
        "plugin.py",
        "            run.running = around\n",
        "            run.running = None\n",
    ),
    Mutation(
        "node ids that change: a test taken for running when it is over (open item 28)",
        "plugin.py",
        "            run.running = around\n",
        "            pass\n",
    ),
    Mutation(
        "node ids that change: a report with the node id of the test that runs taken for that of the test that has it by the classification (open item 28)",
        "plugin.py",
        "if self.running is not None and (nodeid == self.running.nodeid or made and nodeid not in tests):",
        "if self.running is not None and made and nodeid not in tests:",
    ),
    Mutation(
        "node ids that change: a report of another test taken for one of the test that runs (open item 28)",
        "plugin.py",
        "if self.running is not None and (nodeid == self.running.nodeid or made and nodeid not in tests):",
        "if self.running is not None and (nodeid == self.running.nodeid or made):",
    ),
    Mutation(
        "node ids that change: a report whose node id a hook has changed counts for no test (open item 28)",
        "plugin.py",
        "if self.running is not None and (nodeid == self.running.nodeid or made and nodeid not in tests):",
        "if self.running is not None and nodeid == self.running.nodeid:",
    ),
    Mutation(
        "node ids that change: a report of something that is no test counts for the test that runs (open item 28)",
        "plugin.py",
        "if self.running is not None and (nodeid == self.running.nodeid or made and nodeid not in tests):",
        "if self.running is not None and (nodeid == self.running.nodeid or nodeid not in tests):",
    ),
    Mutation(
        "node ids that change: a report that comes when no test runs ends the run with an internal error (open item 28)",
        "plugin.py",
        "if self.running is not None and (nodeid == self.running.nodeid or made and nodeid not in tests):",
        "if nodeid == self.running.nodeid or made and nodeid not in tests:",
    ),
    Mutation(
        "node ids that change: a report that comes when no test runs counts for none, so that the tests that a plugin runs without the hook for it block and stop nothing (open item 28)",
        "plugin.py",
        "        return nodeid if nodeid in tests else None\n",
        "        return nodeid if nodeid in tests and self.running is not None else None\n",
    ),
    Mutation(
        "node ids that change: the start of an attempt told by its node id alone (open item 28)",
        "plugin.py",
        "        test = self._test(nodeid)\n",
        "        test = nodeid if self.classification is not None and nodeid in self.classification.groups else None\n",
    ),
    Mutation(
        "node ids that change: a start with the node id of another test taken for one of the test that runs, whose failures are then not taken back (open item 28)",
        "plugin.py",
        "            self._failures.start(test)\n",
        "            self._failures.start(test if self.running is None else self._test_of(self.running))\n",
    ),
    Mutation(
        "report that a plugin makes gets no attribute (open item 28)",
        "plugin.py",
        '        if not hasattr(report, "waves"):\n'
        "            self._put_attribute(report, self._test(report.nodeid))\n",
        "        pass\n",
    ),
    Mutation(
        "report that a plugin makes gets no attribute when no test runs (open item 28)",
        "plugin.py",
        '        if not hasattr(report, "waves"):\n'
        "            self._put",
        '        if not hasattr(report, "waves") and self.running is not None:\n'
        "            self._put",
    ),
    Mutation(
        "report that has the attribute gets it anew, by its node id (open item 28)",
        "plugin.py",
        '        if not hasattr(report, "waves"):\n'
        "            self._put",
        "        if True:\n"
        "            self._put",
    ),
    Mutation(
        "report that a plugin makes gets the attribute only after the hooks of the plugins (trylast) (open item 28)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator",
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator",
    ),
    Mutation(
        "report that a plugin makes gets the attribute only after the tryfirst hooks (open item 28)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, tryfirst=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator",
        "    @pytest.hookimpl(wrapper=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> Generator",
    ),
    Mutation(
        "report counted before the tryfirst hooks of a conftest file, which can change its outcome (open item 28)",
        "plugin.py",
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:\n"
        '        """Take a report of a test that this process runs',
        "    @pytest.hookimpl(tryfirst=True)\n"
        "    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:\n"
        '        """Take a report of a test that this process runs',
    ),
    Mutation(
        "skip of a test on the first setup report only, so that one made anew says that nothing skipped it (open item 28)",
        "plugin.py",
        "deepcopy(self._skips.get(test))",
        "self._skips.pop(test, None)",
    ),
    Mutation(
        "skip of a test on the setup report of a later attempt that runs, also of another test with its node id (open item 28)",
        "plugin.py",
        "        self._skips.pop(test, None)\n",
        "",
    ),
    Mutation(
        "skip of a report the note itself, so that a plugin that changes it changes that of a setup report made anew (open item 28)",
        "plugin.py",
        "deepcopy(self._skips.get(test))",
        "self._skips.get(test)",
    ),
    Mutation(
        "node ids that change: the block of a test noted under the node id that it has when it is skipped, so that its report does not say it (open item 28)",
        "plugin.py",
        '            self._skips[test] = {"kind": "blocked"',
        '            self._skips[item.nodeid] = {"kind": "blocked"',
    ),
    Mutation(
        "node ids that change: the stop of a test noted under the node id that it has when it is skipped, so that its report does not say it (open item 28)",
        "plugin.py",
        '            self._skips[test] = {"kind": "stopped"',
        '            self._skips[item.nodeid] = {"kind": "stopped"',
    ),
    Mutation(
        "node ids that change: a start with the node id of no test taken for one of the test that runs, whose failures are then not taken back (open item 28)",
        "plugin.py",
        "        test = self._test(nodeid)\n",
        "        test = self._test(nodeid, made=True)\n",
    ),
    Mutation(
        "node ids that change: the test around another not the one that runs again where that one ends with an exception (open item 28)",
        "plugin.py",
        "            return result\n"
        "        finally:\n"
        "            run.running = around\n",
        "            run.running = around\n"
        "            return result\n"
        "        finally:\n"
        "            pass\n",
    ),
    Mutation(
        "report of a worker crash carries no attribute",
        "plugin.py",
        "            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)",
        "            pass",
    ),
    Mutation(
        "attribute of a worker crash set after the other implementations of the hook",
        "plugin.py",
        "        if self._scheduler is not None:\n"
        "            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)\n"
        "        return (yield)",
        "        result = yield\n"
        "        if self._scheduler is not None:\n"
        "            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)\n"
        "        return result",
    ),
    Mutation(
        "attribute of a worker crash set by a tryfirst implementation, not a wrapper",
        "plugin.py",
        '    @pytest.hookimpl(optionalhook=True, wrapper=True)\n'
        '    def pytest_handlecrashitem(self, crashitem: str, report: pytest.TestReport) -> Generator[None, object, object]:\n'
        '        """Put the attribute waves on the report of a worker crash, which pytest-xdist makes here (open item 19).\n'
        '\n'
        '        The report carries nothing from the worker.  pytest-xdist calls this\n'
        '        hook with it before it reports the test, so the attribute comes from\n'
        '        the classification of the scheduler.  It is set before the\n'
        '        implementations that are not wrappers run, and before the wrappers\n'
        '        that pluggy enters after this one: every trylast wrapper, and the\n'
        '        plain wrappers registered before this plugin.  A tryfirst wrapper,\n'
        '        and a plain wrapper registered after this plugin, find it only after\n'
        '        their yield, an accepted limit (open item 19); every implementation\n'
        '        of pytest_runtest_logreport finds it.  The hook is firstresult: an\n'
        '        implementation that returns a value ends the call, also one that a\n'
        '        plugin registers after this one, which pluggy calls first.  A wrapper\n'
        '        runs whatever they return.  The crash item is never a test that\n'
        '        pytest-waves skips, so the skip is None.  In a run without the\n'
        '        scheduler there is nothing to do.\n'
        '        """\n'
        '        if self._scheduler is not None:\n'
        '            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)\n'
        '        return (yield)\n',
        '    @pytest.hookimpl(optionalhook=True, tryfirst=True)\n'
        '    def pytest_handlecrashitem(self, crashitem: str, report: pytest.TestReport) -> Generator[None, object, object]:\n'
        '        """Put the attribute waves on the report of a worker crash, which pytest-xdist makes here (open item 19).\n'
        '\n'
        '        The report carries nothing from the worker.  pytest-xdist calls this\n'
        '        hook with it before it reports the test, so the attribute comes from\n'
        '        the classification of the scheduler.  It is set before the\n'
        '        implementations that are not wrappers run, and before the wrappers\n'
        '        that pluggy enters after this one: every trylast wrapper, and the\n'
        '        plain wrappers registered before this plugin.  A tryfirst wrapper,\n'
        '        and a plain wrapper registered after this plugin, find it only after\n'
        '        their yield, an accepted limit (open item 19); every implementation\n'
        '        of pytest_runtest_logreport finds it.  The hook is firstresult: an\n'
        '        implementation that returns a value ends the call, also one that a\n'
        '        plugin registers after this one, which pluggy calls first.  A wrapper\n'
        '        runs whatever they return.  The crash item is never a test that\n'
        '        pytest-waves skips, so the skip is None.  In a run without the\n'
        '        scheduler there is nothing to do.\n'
        '        """\n'
        '        if self._scheduler is not None:\n'
        '            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)\n'
        '        return None\n',
    ),
    Mutation(
        "attribute put on the report of a crash in a run that pytest-waves does not distribute, with the value None",
        "plugin.py",
        "        if self._scheduler is not None:\n"
        "            report.waves = _attribute(self._scheduler.classification.groups[crashitem], None)\n",
        "        report.waves = (\n"
        "            None if self._scheduler is None else _attribute(self._scheduler.classification.groups[crashitem], None)\n"
        "        )\n",
    ),
    Mutation(
        "hook of pytest-xdist not optional (pytest_handlecrashitem)",
        "plugin.py",
        "    @pytest.hookimpl(optionalhook=True, wrapper=True)\n    def pytest_handlecrashitem",
        "    @pytest.hookimpl(wrapper=True)\n    def pytest_handlecrashitem",
    ),
    Mutation(
        "name of a wave in the attribute as the marker gives it, not as a plain str",
        "plugin.py",
        '    return {"wave": _plain(group.wave), "group": _group(group), "skip": skip}',
        '    return {"wave": group.wave, "group": _group(group), "skip": skip}',
    ),
    Mutation(
        "key of a group in the attribute as the marker gives it, not as a plain str",
        "plugin.py",
        '    return {"kind": group.kind, "key": _plain(group.key)}',
        '    return {"kind": group.kind, "key": group.key}',
    ),
    Mutation(
        "wave of a cause as the marker gives it, not as a plain str",
        "plugin.py",
        '    return {"wave": _plain(wave), "group": None',
        '    return {"wave": wave, "group": None',
    ),
    Mutation(
        "name made plain with str(), which a subclass of str may override",
        "plugin.py",
        "    return str.__str__(name)",
        "    return str(name)",
    ),
    Mutation(
        "one dict for a group, shared by the reports and the causes (the group made once)",
        "plugin.py",
        "\ndef _group(group: Group) -> dict[str, str]:",
        '\n@__import__("functools").cache\ndef _group(group: Group) -> dict[str, str]:',
    ),
    Mutation(
        "empty name of a wave in the cause of the attribute given as None",
        "plugin.py",
        '"wave": _plain(wave), "group": None if',
        '"wave": _plain(wave) or None, "group": None if',
    ),
    # plugin.py: whole-group selection (open item 21)
    Mutation(
        "whole-group selection: children copied by a plain wrapper, after --lf dropped tests from a module's report",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n    def pytest_make_collect_report",
        "    @pytest.hookimpl(wrapper=True)\n    def pytest_make_collect_report",
    ),
    Mutation(
        "whole-group selection: a reference kept to the children of a report, which --lf filters in place",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n",
        "        self._children[id(collector)] = children\n",
    ),
    Mutation(
        "whole-group selection: a reference kept to the children of the report of a pytest.File in a module, such as a describe block, which --lf filters in place (open item 28)",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n",
        "        inside = isinstance(collector, pytest.File) and collector.parent.getparent(pytest.File) is not None\n"
        "        self._children[id(collector)] = children if inside else list(children)\n",
    ),
    Mutation(
        "whole-group selection: children kept by node id, so a module and its doctests share them",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n"
        "        self._reported.setdefault(collector.nodeid, []).append(collector)\n",
        "        self._reported.setdefault(collector.nodeid, []).append(collector)\n"
        "        self._children.update(dict.fromkeys(map(id, self._reported[collector.nodeid]), list(children)))\n",
    ),
    Mutation(
        "whole-group selection: a collection checked whatever ended it",
        "plugin.py",
        "        return (\n"
        "            (pending is None or pending is self._pending)\n"
        "            and not session.shouldfail\n"
        "            and not session.shouldstop\n"
        "        )\n",
        "        return True\n",
    ),
    Mutation(
        "whole-group selection: a whole collection told by session.shouldfail alone",
        "plugin.py",
        "        return (\n"
        "            (pending is None or pending is self._pending)\n"
        "            and not session.shouldfail\n"
        "            and not session.shouldstop\n"
        "        )\n",
        "        return not session.shouldfail\n",
    ),
    Mutation(
        "whole-group selection: the exception pending at the end of the collection compared with none, not with the note",
        "plugin.py",
        "            (pending is None or pending is self._pending)\n",
        "            pending is None\n",
    ),
    Mutation(
        "whole-group selection: a collection that Ctrl-C ended checked (open item 21, decision 15)",
        "plugin.py",
        "            (pending is None or pending is self._pending)\n",
        "            (pending is None or pending is self._pending or isinstance(pending, KeyboardInterrupt))\n",
    ),
    Mutation(
        "whole-group selection: the exception pending at the end of the collection not read",
        "plugin.py",
        "            (pending is None or pending is self._pending)\n            and not session.shouldfail\n",
        "            not session.shouldfail\n",
    ),
    Mutation(
        "whole-group selection: session.shouldstop not read",
        "plugin.py",
        "            and not session.shouldstop\n",
        "",
    ),
    Mutation(
        "whole-group selection: session.shouldfail not read",
        "plugin.py",
        "            and not session.shouldfail\n",
        "",
    ),
    Mutation(
        "whole-group selection: not checked after any collection error under --maxfail, also below its limit",
        "plugin.py",
        "            and not session.shouldfail\n",
        '            and not (session.testsfailed and session.config.getoption("maxfail"))\n',
    ),
    Mutation(
        "whole-group selection: the note made when the wrapper completes, the pending exception compared",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n"
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n",
        "        self._collection.own = False\n"
        "        try:\n"
        "            result = yield\n"
        "            self._pending = sys.exc_info()[1]\n"
        "            return result\n"
        "        finally:\n"
        "            self._collection.own = True\n",
    ),
    Mutation(
        "whole-group selection: the note made when the wrapper completes, the pending exception not compared",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n"
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        '        """Whether the collection is whole, at its very end (pytest_collection_finish; decision 15)."""\n'
        "        pending = sys.exc_info()[1]\n"
        "        return (\n"
        "            (pending is None or pending is self._pending)\n",
        "        self._collection.own = False\n"
        "        try:\n"
        "            result = yield\n"
        "            self._completed = True\n"
        "            return result\n"
        "        finally:\n"
        "            self._collection.own = True\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        "        return (\n"
        '            getattr(self, "_completed", False)\n',
    ),
    Mutation(
        "whole-group selection: the check made only where the wrapper of pytest_collection_modifyitems was entered",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n"
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        '        """Whether the collection is whole, at its very end (pytest_collection_finish; decision 15)."""\n'
        "        pending = sys.exc_info()[1]\n"
        "        return (\n"
        "            (pending is None or pending is self._pending)\n",
        "        self._entered = True\n"
        "        self._pending = sys.exc_info()[1]\n"
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        '        """Whether the collection is whole, at its very end (pytest_collection_finish; decision 15)."""\n'
        "        pending = sys.exc_info()[1]\n"
        "        return (\n"
        '            getattr(self, "_entered", False)\n'
        "            and (pending is None or pending is self._pending)\n",
    ),
    Mutation(
        "whole-group selection: the note kept from an earlier collection of the session",
        "plugin.py",
        "            collection = self._collection if self._whole(session) else None\n            self._pending = None\n",
        "            collection = self._collection if self._whole(session) else None\n",
    ),
    Mutation(
        "whole-group selection: the note reset only where the check is made",
        "plugin.py",
        "            collection = self._collection if self._whole(session) else None\n            self._pending = None\n",
        "            collection = self._collection if self._whole(session) else None\n"
        "            if collection is not None:\n"
        "                self._pending = None\n",
    ),
    Mutation(
        "whole-group selection: the note reset after the classification, not once it is read",
        "plugin.py",
        "            self._pending = None\n"
        "            classification = classify(session.config, session.items, collection, self._collection.files)\n",
        "            classification = classify(session.config, session.items, collection, self._collection.files)\n"
        "            self._pending = None\n",
    ),
    Mutation(
        "whole-group selection: the note made at session start, not when the wrapper is entered",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n"
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n",
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n"
        "\n"
        "    def pytest_sessionstart(self) -> None:\n"
        "        self._pending = sys.exc_info()[1]\n",
    ),
    Mutation(
        "whole-group selection: the exception pending at session start noted where the wrapper is never entered",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True)\n    def pytest_collection_modifyitems(self) -> Generator[None, None, None]:\n",
        "    def pytest_sessionstart(self) -> None:\n        self._pending = sys.exc_info()[1]\n\n"
        "    @pytest.hookimpl(wrapper=True)\n    def pytest_collection_modifyitems(self) -> Generator[None, None, None]:\n",
    ),
    Mutation(
        "whole-group selection: the pending exception compared with the note by its type, not by identity",
        "plugin.py",
        "            (pending is None or pending is self._pending)\n",
        "            (pending is None or type(pending) is type(self._pending))\n",
    ),
    Mutation(
        "whole-group selection: not checked with --collect-only",
        "plugin.py",
        "            collection = self._collection if self._whole(session) else None\n",
        '            collection = self._collection if self._whole(session) and not session.config.getoption("collectonly") else None\n',
    ),
    Mutation(
        "whole-group selection: not checked with --waves-plan",
        "plugin.py",
        "            collection = self._collection if self._whole(session) else None\n",
        '            collection = self._collection if self._whole(session) and not session.config.getoption("waves_plan") else None\n',
    ),
    Mutation(
        "whole-group selection: a collector whose own collection failed collected again for the check",
        "plugin.py",
        "        self._collection.add(collector, children)\n",
        "        self._collection.add(collector, children)\n"
        "        if report.failed:\n"
        "            del self._collection._children[id(collector)]\n",
    ),
    Mutation(
        "whole-group selection: a result of a report that can be read only once read before pytest reads it, so that its tests do not run (open item 28)",
        "plugin.py",
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n",
        "",
    ),
    Mutation(
        "whole-group selection: a list in place of a result of a report that can be read only once, so that a project that uses nothing of pytest-waves ends with an internal error where it leads back to its collector (open item 28)",
        "plugin.py",
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n",
        "                report.result = children\n",
    ),
    Mutation(
        "whole-group selection: a result of a report that can be read only once left to pytest, so that a test of it that is left out is missed (open item 28)",
        "plugin.py",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n"
        "                children = list(children)\n"
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):\n"
        "                children = []\n",
    ),
    Mutation(
        "whole-group selection: a new list made of each result of a report, so that pytest does not go through the list that a hook gave it and can still change (open item 28)",
        "plugin.py",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n",
        "            if True:\n",
    ),
    Mutation(
        "whole-group selection: a new list made of each result of a report that is no list, also of a sequence that a hook gave it and can still change (open item 28)",
        "plugin.py",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n",
        "            if not isinstance(children, list):\n",
    ),
    Mutation(
        "whole-group selection: a result of a report that has a length taken for one that can be read again, so that the tests of a bar over an iterator are lost (open item 28)",
        "plugin.py",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n",
        "            if not hasattr(children, \"__len__\"):\n",
    ),
    Mutation(
        "whole-group selection: a list made of a set or of a dict that a hook gives a report (open item 28)",
        "plugin.py",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n",
        "            if not isinstance(children, Sequence):\n",
    ),
    Mutation(
        "whole-group selection: a result that can be read only once read in the reports of modules and classes alone (open item 28)",
        "plugin.py",
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n",
        "            if isinstance(collector, (pytest.Module, pytest.Class)) and not isinstance(children, (Sequence, Set, Mapping, MappingView)):\n",
    ),
    Mutation(
        "whole-group selection: the tests of a result that can be read only once given to pytest in another order (open item 28)",
        "plugin.py",
        "                children = list(children)\n",
        "                children = [*children][::-1]\n",
    ),
    Mutation(
        "whole-group selection: a usage error of a hook in the check lost when the session collects once more, so that a part of the group runs (open item 28)",
        "plugin.py",
        "                self._children.pop(id(collector), None)\n",
        "",
    ),
    Mutation(
        "whole-group selection: a collector whose collection a hook ends with an exception before pytest-waves sees it start collected again at each later end (open item 28)",
        "plugin.py",
        "                if id(collector) not in self._children:  # it came before pytest_collectstart of pytest-waves\n"
        "                    self.add(collector, [])\n",
        "",
    ),
    Mutation(
        "whole-group selection: an exception of a hook that comes once the collector counts as one that reported no error (open item 28)",
        "plugin.py",
        "            if report.failed:\n",
        "            if report.failed and not self._children[id(collector)]:\n",
    ),
    Mutation(
        "whole-group selection: an exception of a hook that is no Exception, as asyncio.CancelledError, in the check ends the run with an internal error (decision 4)",
        "plugin.py",
        "except BaseException as error:",
        "except (Exception, SystemExit, pytest.skip.Exception, pytest.fail.Exception) as error:",
    ),
    Mutation(
        "whole-group selection: a result of a report that can be read only once read when its collector is no longer being collected, so that what it has the session collect counts and every run is refused (open item 28)",
        "plugin.py",
        "            children = report.result\n"
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n"
        "                children = list(children)\n"
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n"
        "        finally:\n"
        "            self._collection.own = own\n",
        "        finally:\n"
        "            self._collection.own = own\n"
        "        children = report.result\n"
        "        if not isinstance(children, (Sequence, Set, Mapping, MappingView)):\n"
        "            children = list(children)\n"
        "            report.result = iter(children) if isinstance(report.result, Iterator) else children\n",
    ),
    Mutation(
        "whole-group selection: the children of the first report of a collector kept, not those of its last",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n",
        "        self._children[id(collector)] = self._children.get(id(collector)) or list(children)\n",
    ),
    Mutation(
        "whole-group selection: what is around a collector left out of its report, so that a part passes of a module where the session has collected the collector for each backend, made in the module, before it gives that one (open item 28)",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n",
        "        children = [child for child in children if child not in collector.listchain()]\n"
        "        self._children[id(collector)] = list(children)\n",
    ),
    Mutation(
        "whole-group selection: what has the place of a collector left out of its report, so that a part passes of a module where a collector in the place of a test gives it once for each backend (open item 28)",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n",
        "        children = [child for child in children if self.place(child) != self.place(collector)]\n"
        "        self._children[id(collector)] = list(children)\n",
    ),
    Mutation(
        "whole-group selection: each place in a report given before the next one is taken, so that the run ends with an internal error where a collector in a class gives the class twice before a report lists it (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n",
        "            places.append(self._place(child, collector, before[label]))\n"
        "            child.__dict__[_PLACE] = places[-1]\n",
    ),
    Mutation(
        "whole-group selection: a module that is given in its own report left in the place that it had before, so that a part passes without the tests of its last report (open item 28)",
        "plugin.py",
        "            child.__dict__[_PLACE] = place\n",
        "            if child is not collector:\n"
        "                child.__dict__[_PLACE] = place\n",
    ),
    Mutation(
        "whole-group selection: what has the node id of a collector left out of its report, so that a module of a plugin with the node id of the collector that makes it has no tests (open item 28)",
        "plugin.py",
        "        self._children[id(collector)] = list(children)\n",
        "        children = [child for child in children if child.nodeid != collector.nodeid]\n"
        "        self._children[id(collector)] = list(children)\n",
    ),
    Mutation(
        "whole-group selection: the reports followed without end where they lead back to a collector, so that the run ends with an internal error (open item 28)",
        "plugin.py",
        "        way: dict[int, pytest.Collector] = {}\n"
        "        lister = self._lister(node)\n"
        "        while lister is not None and not _of_directory(lister) and id(lister) not in way:\n"
        "            way[id(lister)] = lister\n"
        "            lister = self._lister(lister)\n"
        "        return [*way.values()]\n",
        "        lister = self._lister(node)\n"
        "        return [] if lister is None or _of_directory(lister) else [lister, *self._way(lister)]\n",
    ),
    Mutation(
        "whole-group selection: a collector that a hook makes anew in each report of one in it collected without end (open item 28)",
        "plugin.py",
        "            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:\n",
        "            if False:\n",
    ),
    Mutation(
        "whole-group selection: the reports followed only until they come back to the node or to the first collector on the way, so that a run does not end where they lead back to a later one (open item 28)",
        "plugin.py",
        "        while lister is not None and not _of_directory(lister) and id(lister) not in way:\n",
        "        while lister is not None and not _of_directory(lister) and lister is not node and id(lister) not in [*way][:1]:\n",
    ),
    Mutation(
        "whole-group selection: thirty collectors taken for many, so that the tests of the last modules are missed that a module class gives one in the report of the other (open item 28)",
        "plugin.py",
        "_MANY = 50\n",
        "_MANY = 30\n",
    ),
    Mutation(
        "whole-group selection: the third of many modules, one in the report of the other, taken for one made without end, so that its tests are missed (open item 28)",
        "plugin.py",
        "            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:\n",
        "            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 1:\n",
    ),
    Mutation(
        "whole-group selection: the fourth of the modules that a module class gives one in the report of the other taken for one made without end, so that its tests are missed (open item 28)",
        "plugin.py",
        "            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:\n",
        "            if [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:\n",
    ),
    Mutation(
        "whole-group selection: each module of a file counted twice, when its collection starts and with its report, so that the last tests are missed of fifty-one modules made one in the report of the other (open item 28)",
        "plugin.py",
        "            many = len({*map(id, self._reported.get(collector.nodeid, []))}) > _MANY\n",
        "            many = len(self._reported.get(collector.nodeid, [])) > _MANY\n",
    ),
    Mutation(
        "whole-group selection: many modules that a module class gives in one report taken for ones made without end, so that their tests are missed (open item 28)",
        "plugin.py",
        "            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:\n",
        "            if many:\n",
    ),
    Mutation(
        "whole-group selection: every collector that leads to one counted before the check takes it for one made without end, not only those with its node id, so that the tests of a class in a class are missed in the last of many modules of a file (open item 28)",
        "plugin.py",
        "            if many and [one.nodeid for one in self._way(collector)].count(collector.nodeid) > 2:\n",
        "            if many and len(self._way(collector)) > 2:\n",
    ),
    Mutation(
        "whole-group selection: what is in a class that stands in the reports of two files collected for the check without end where it leads back to its module, so that the run ends with an internal error (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child):\n",
    ),
    Mutation(
        "whole-group selection: of the sections of a file that have one name only the first collected for the check, so that a part passes that leaves out a test of another (open item 28)",
        "plugin.py",
        "        read.add(id(collector))\n"
        "        for child in self.children(collector):\n"
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "        read.add(collector.nodeid)\n"
        "        for child in self.children(collector):\n"
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and child.nodeid not in read:\n",
    ),
    Mutation(
        "whole-group selection: a section of a file that is a file itself not collected for the check, so that a part passes that leaves out a test in it (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and not isinstance(child, pytest.File) and not _of_directory(child) and id(child) not in read:\n",
    ),
    Mutation(
        "whole-group selection: a section of a file that is no part of the file by its parents not collected for the check, so that a part passes that leaves out a test in it (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and _file(child) == _file(collector) and not _of_directory(child) and id(child) not in read:\n",
    ),
    Mutation(
        "whole-group selection: two directories that a hook gives each in the report of a module in the other read without end, so that the run ends with an internal error (open item 28)",
        "classify.py",
        "    if id(children) in read:\n        return []\n",
        "",
    ),
    Mutation(
        "whole-group selection: directories that a hook gives in the reports of each other's modules read once for every order of these modules, so that a run takes years with a few dozen of them (open item 28)",
        "classify.py",
        "    if id(children) in read:\n        return []\n    read[id(children)] = children\n",
        "    if id(node) in read:\n        return []\n    read = {**read, id(node): children}\n",
    ),
    Mutation(
        "whole-group selection: the module collectors of a file in the reverse order of their reports",
        "plugin.py",
        "        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]\n",
        "        nodes = [node for node in reversed(self._like(modules)) if isinstance(node, pytest.Module)]\n",
    ),
    Mutation(
        "whole-group selection: only pytest's own module collectors are module collectors of the file",
        "plugin.py",
        "        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]\n",
        '        nodes = [node for node in self._like(modules) if type(node).__name__ in ("Module", "DoctestModule")]\n',
    ),
    Mutation(
        "whole-group selection: a collector collected for the check by its collect() alone, without the hooks of collect_one_node, a failure or a skip raised out of the check",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        "                self._children[id(collector)] = list(collector.collect())\n"
        "                report = type('R', (), {'failed': False, 'longrepr': ''})()\n",
    ),
    Mutation(
        "whole-group selection: a collector that exits when it is collected for the check ends the run with an internal error (decision 4)",
        "plugin.py",
        "pytest.UsageError, pytest.Session.Failed):",
        "pytest.UsageError, pytest.Session.Failed, SystemExit):",
    ),
    Mutation(
        "whole-group selection: a hook that raises an exception when a collector is collected for the check ends the run with an internal error (decision 4)",
        "plugin.py",
        "except BaseException as error:",
        "except (SystemExit, pytest.skip.Exception, pytest.fail.Exception) as error:",
    ),
    Mutation(
        "whole-group selection: a hook that calls pytest.skip outside of pytest's own report when a collector is collected for the check ends the run with an internal error (decision 4)",
        "plugin.py",
        "pytest.UsageError, pytest.Session.Failed):",
        "pytest.UsageError, pytest.Session.Failed, pytest.skip.Exception):",
    ),
    Mutation(
        "whole-group selection: a hook that calls pytest.fail outside of pytest's own report when a collector is collected for the check ends the run with an internal error (decision 4)",
        "plugin.py",
        "pytest.UsageError, pytest.Session.Failed):",
        "pytest.UsageError, pytest.Session.Failed, pytest.fail.Exception):",
    ),
    Mutation(
        "whole-group selection: pytest.exit in a hook when a collector is collected for the check a collector that fails to collect, so that the run does not end as it says (decision 4)",
        "plugin.py",
        "except (KeyboardInterrupt, Exit, pytest.UsageError, pytest.Session.Failed):",
        "except (KeyboardInterrupt, pytest.UsageError, pytest.Session.Failed):",
    ),
    Mutation(
        "whole-group selection: a usage error of a hook when a collector is collected for the check a collector that fails to collect (decision 4)",
        "plugin.py",
        "except (KeyboardInterrupt, Exit, pytest.UsageError, pytest.Session.Failed):",
        "except (KeyboardInterrupt, Exit, pytest.Session.Failed):",
    ),
    Mutation(
        "whole-group selection: the end after so many failures a collector that fails to collect when it comes in the check (decision 4)",
        "plugin.py",
        "except (KeyboardInterrupt, Exit, pytest.UsageError, pytest.Session.Failed):",
        "except (KeyboardInterrupt, Exit, pytest.UsageError):",
    ),
    Mutation(
        "whole-group selection: Ctrl-C in the check a collector that fails to collect (decision 4)",
        "plugin.py",
        "except (KeyboardInterrupt, Exit, pytest.UsageError, pytest.Session.Failed):",
        "except (Exit, pytest.UsageError, pytest.Session.Failed):",
    ),
    Mutation(
        "whole-group selection: the exception of pytest.exit looked up in the function that is there, which can be one of a plugin's own, where the check collects (open item 28)",
        "plugin.py",
        "except (KeyboardInterrupt, Exit, pytest.UsageError, pytest.Session.Failed):",
        "except (KeyboardInterrupt, pytest.exit.Exception, pytest.UsageError, pytest.Session.Failed):",
    ),
    Mutation(
        "whole-group selection: a collector whose collection exits collected again for the check, though a wrapper of a conftest made a report of it (open item 28)",
        "plugin.py",
        "        self._collection.add(collector, [])\n",
        "        pass\n",
    ),
    Mutation(
        "whole-group selection: a module whose collection exits collected again for the check, though a wrapper of a conftest made a report of it (open item 28)",
        "plugin.py",
        "        self._collection.add(collector, [])\n",
        "        if not isinstance(collector, pytest.File):\n"
        "            self._collection.add(collector, [])\n",
    ),
    Mutation(
        "whole-group selection: a collector counts as one that reported only where its report, or the exception, comes to the wrapper of pytest-waves (open item 28)",
        "plugin.py",
        "        try:\n"
        "            report = yield\n"
        "            children = report.result\n"
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n"
        "                children = list(children)\n"
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n"
        "        finally:\n"
        "            self._collection.own = own\n"
        "        self._collection.add(collector, children)\n"
        "        if isinstance(collector, pytest.File):\n"
        "            self._collection.files.append(collector)\n"
        "        return report\n"
        "\n"
        "    def pytest_collectstart(self, collector: pytest.Collector) -> None:\n",
        "        try:\n"
        "            report = yield\n"
        "            children = report.result\n"
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n"
        "                children = list(children)\n"
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n"
        "        except BaseException:\n"
        "            self._collection.add(collector, [])\n"
        "            raise\n"
        "        finally:\n"
        "            self._collection.own = own\n"
        "        self._collection.add(collector, children)\n"
        "        if isinstance(collector, pytest.File):\n"
        "            self._collection.files.append(collector)\n"
        "        return report\n"
        "\n"
        "    def _start(self, collector: pytest.Collector) -> None:\n",
    ),
    Mutation(
        "whole-group selection: one module collector of each class for a file, the first that reported (--keep-duplicates)",
        "plugin.py",
        "        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]\n",
        "        nodes = list({type(node): node for node in reversed(self._like(modules)) if isinstance(node, pytest.Module)}.values())[::-1]\n",
    ),
    Mutation(
        "whole-group selection: a file that a plugin collects in another as well counted there, though no selected test is in it (open item 28)",
        "plugin.py",
        "        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))\n",
        "        given = [one for one in given if _file(one) in files or _path(one) not in paths]\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a file that a plugin collects in another as well counted there, though no selected test is in it (open item 28)",
        "plugin.py",
        "        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))\n",
        "        nodes = [one for one in nodes if _file(one) in files or _path(one) not in paths]\n",
    ),
    Mutation(
        "whole-group selection: of a class with one node id in two files only that in the files of the selected tests checked (open item 28)",
        "plugin.py",
        "        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))\n",
        "        nodes, given = ([one for one in some if _file(one) in files] for some in (nodes, given))\n",
    ),
    Mutation(
        "whole-group selection: a class with one node id in two files, to which a plugin gives one path, taken for one in two copies of a file (open item 28)",
        "plugin.py",
        "        paths = {_path(one) for one in of_selected}\n"
        "        given = self._given[kind].get(of_selected[0].nodeid, {}).items()\n"
        "        # A directory that a hook makes in one has no place but its path, which does not say whose report lists it.\n"
        "        given = [one for place, one in given if len(place) > 1 and self._in_the_run(self._last[place[:-1]])]\n"
        "        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))\n",
        "        paths = {one.path for one in of_selected}\n"
        "        given = self._given[kind].get(of_selected[0].nodeid, {}).items()\n"
        "        # A directory that a hook makes in one has no place but its path, which does not say whose report lists it.\n"
        "        given = [one for place, one in given if len(place) > 1 and self._in_the_run(self._last[place[:-1]])]\n"
        "        nodes, given = ([one for one in some if _file(one) in files or one.path not in paths] for some in (nodes, given))\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class with one node id in two files not counted where a plugin gives the class one path in both (open item 28)",
        "plugin.py",
        "        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))\n",
        "        nodes = [one for one in nodes if _file(one) in files or _path(one) not in paths]\n"
        "        given = [one for one in given if _file(one) in files]\n",
    ),
    Mutation(
        "whole-group selection: of the paths of the files of the selected tests only that of the first compared, so that a copy of another of them counts (open item 28)",
        "plugin.py",
        "        paths = {_path(one) for one in of_selected}\n",
        "        paths = {_path(of_selected[0])}\n",
    ),
    Mutation(
        "whole-group selection: of the paths of the files of the selected tests only that of the last compared, so that a copy of another of them counts (open item 28)",
        "plugin.py",
        "        paths = {_path(one) for one in of_selected}\n",
        "        paths = {_path(of_selected[-1])}\n",
    ),
    Mutation(
        "whole-group selection: two files of one name in two directories taken for two copies of one file (open item 28)",
        "plugin.py",
        "    return None if file is None else file.path\n",
        "    return None if file is None else file.path.name\n",
    ),
    Mutation(
        "whole-group selection: of two files with a class of one node id only that of the first selected test counted (open item 28)",
        "plugin.py",
        "        nodes, given = ([one for one in some if _file(one) in files or _path(one) not in paths] for some in (nodes, given))\n",
        "        nodes, given = ([one for one in some if _file(one) == _file(of_selected[0]) or _path(one) not in paths] for some in (nodes, given))\n",
    ),
    Mutation(
        "whole-group selection: of a file that a plugin collects in another as well only the copy counted that the first selected test is in (open item 28)",
        "plugin.py",
        "        files = {_file(one) for one in of_selected}\n",
        "        files = {_file(one) for one in of_selected[:1]}\n",
    ),
    Mutation(
        "whole-group selection: of several objects of a module only the last checked (open item 28)",
        "plugin.py",
        '        return self._with_given("module", modules, nodes)\n',
        '        return self._with_given("module", modules, {self.place(node): node for node in nodes}.values())\n',
    ),
    Mutation(
        "whole-group selection: a module that a plugin makes in a file that includes another collected for the check of that one (open item 28)",
        "plugin.py",
        "                if _file(node) in files and not _of_directory(node):\n",
        "                if not _of_directory(node):\n",
    ),
    Mutation(
        "whole-group selection: a module that a plugin makes in a module, with the node id of another file, read as a module of that file, for which it asks (open item 28)",
        "plugin.py",
        "        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]\n"
        '        nodes = [node for node in nodes if collectors_of_groups(node)["module"].nodeid == modules[0].nodeid]\n',
        "        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]\n",
    ),
    Mutation(
        "whole-group selection: the module collectors of a file that a plugin collects in a module missed, such as its doctests or a second object of it (open item 28)",
        "plugin.py",
        "collectors_of_groups(node)[\"module\"].nodeid == modules[0].nodeid",
        "next(one for one in node.listchain() if isinstance(one, pytest.Module)).nodeid == modules[0].nodeid",
    ),
    Mutation(
        "whole-group selection: the directory around a class with no file above it collected for the check, where the run does not collect it (open item 28)",
        "plugin.py",
        "                if _file(node) in files and not _of_directory(node):\n",
        "                if _file(node) in files:\n",
    ),
    Mutation(
        "whole-group selection: a package around a class with no file above it collected for the check, where the run does not collect it (open item 28)",
        "plugin.py",
        "                if _file(node) in files and not _of_directory(node):\n",
        "                if _file(node) in files and (not _of_directory(node) or isinstance(node, pytest.Package)):\n",
    ),
    Mutation(
        "whole-group selection: a directory that a plugin collects with a collector that is no pytest.Directory collected for the check of a class in it with no file above it (open item 28)",
        "plugin.py",
        "                if _file(node) in files and not _of_directory(node):\n",
        "                if _file(node) in files and not isinstance(node, pytest.Directory):\n",
    ),
    Mutation(
        "whole-group selection: the file of a module that a plugin makes inside another taken to be that module, so that it is collected for the check of the file whose node id it has (open item 28)",
        "plugin.py",
        "    file = _collector_of_file(node)\n"
        "    return None if file is None else file.nodeid\n",
        "    file = node.getparent(pytest.File)\n"
        "    return None if file is None else file.nodeid\n",
    ),
    Mutation(
        "whole-group selection: a pytest.Module that a report lists but that has none itself missed, where a plugin gives two in a file of its own one node id (open item 28)",
        "plugin.py",
        "        nodes = [node for node in self._like(modules) if isinstance(node, pytest.Module)]\n",
        "        nodes = [node for node in self._reported.get(modules[0].nodeid, []) if isinstance(node, pytest.Module)]\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of another collector missed (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return nodes if kind == "module" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: a test that a hook gives beside its module missed (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return nodes or given if kind == "module" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: a block that a hook gives in place of its module missed, which is a pytest.Module as well (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return [*nodes, *(one for one in given if not isinstance(one, pytest.Module))] if kind == "module" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: a test that is given beside a module of a type of a plugin missed (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        '                    if _in_file(holder) != around.get(kind) and (kind == "class" or type(holder) is pytest.Module):\n',
    ),
    Mutation(
        "whole-group selection: a test that is given beside a module that a plugin makes in a file of its own noted for the file (open item 28)",
        "classify.py",
        '    holders = {"class": node.getparent(pytest.Class), "module": _outermost(node, pytest.Module)}\n',
        '    holders = {"class": node.getparent(pytest.Class), "module": _outermost(node, pytest.File)}\n',
    ),
    Mutation(
        "whole-group selection: the error names a module that a plugin makes in a file of its own where a test is given beside it, which the names do not run (open item 28)",
        "classify.py",
        "    names = None if elsewhere else _names(nodes[0], collection)\n",
        '    if group.kind == "module":\n'
        "        nodes = [node for node in nodes if isinstance(node, pytest.Module)]\n"
        "    names = None if elsewhere else _names(nodes[0], collection)\n",
    ),
    Mutation(
        "whole-group selection: the tests that a hook gives beside their module taken for all of the module (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return given or nodes if kind == "module" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: the tests that a hook gives beside their module named before those of the report of the module (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return [*given, *nodes] if kind == "module" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of another collector asks for nothing (open item 28)",
        "classify.py",
        "    nodes = [node]\n",
        "    nodes = []\n",
    ),
    Mutation(
        "whole-group selection: a module collector in the module, with its node id, read for what asks as a block is, not as the module (open item 28)",
        "classify.py",
        "    if isinstance(node, pytest.Module) and collection.reported(node):\n",
        "    if _child(key, node) is None and collection.reported(node):\n",
    ),
    Mutation(
        "whole-group selection: a class of the module that only the report of a module collector in the module lists asks for nothing (open item 28)",
        "classify.py",
        "        if isinstance(child, pytest.Class):\n",
        "        if isinstance(child, pytest.Class) and (not isinstance(node, pytest.Module) or _child(key, node) is None):\n",
    ),
    Mutation(
        "whole-group selection: a pytest.Module in the module read for what asks as the module is, so that the marker of a class around it asks (open item 28)",
        "classify.py",
        '    if _child(key, node) is None and _asks(node, ("module", "class")):  # the module itself, not a pytest.Module in it\n',
        '    if isinstance(node, pytest.Module) and _asks(node, ("module", "class")):\n',
    ),
    Mutation(
        'whole-group selection: a class that a hook gives in the report of the directory read for what asks as the module is, so that its by="class" asks (open item 28)',
        "classify.py",
        '    if _child(key, node) is None and _asks(node, ("module", "class")):  # the module itself, not a pytest.Module in it\n',
        '    if (_child(key, node) is None or isinstance(node, pytest.Class)) and _asks(node, ("module", "class")):\n',
    ),
    Mutation(
        "whole-group selection: a test of a collector that a plugin made in the class asks where a hook gives it in place of the collector (open item 28)",
        "classify.py",
        "        node if isinstance(node, pytest.Item) and isinstance(node.parent, pytest.Class) else node.getparent(pytest.Class)\n",
        "        node if isinstance(node, pytest.Item) else node.getparent(pytest.Class)\n",
    ),
    Mutation(
        "whole-group selection: a test of a block that a hook gives in the report of the directory taken for one of the block, not of the module around it (open item 28)",
        "classify.py",
        '    holders = {"class": node.getparent(pytest.Class), "module": _outermost(node, pytest.Module)}\n',
        '    holders = {"class": node.getparent(pytest.Class), "module": node.getparent(pytest.Module)}\n',
    ),
    Mutation(
        "whole-group selection: a test of a nested class that a hook gives in the report of the module taken for one of the class around that (open item 28)",
        "classify.py",
        '    holders = {"class": node.getparent(pytest.Class), "module": _outermost(node, pytest.Module)}\n',
        '    holders = {"class": next((one for one in node.listchain() if isinstance(one, pytest.Class)), None), "module": _outermost(node, pytest.Module)}\n',
    ),
    Mutation(
        "whole-group selection: the reports of the collection for the check passed to pytest_collectreport",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        "                report = collect_one_node(collector)\n                collector.ihook.pytest_collectreport(report=report)\n",
    ),
    Mutation(
        "whole-group selection: the tests of a collector collected for the check passed to pytest_itemcollected",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        "                report = collect_one_node(collector)\n"
        "                for child in report.result:\n"
        "                    if isinstance(child, pytest.Item):\n"
        "                        child.ihook.pytest_itemcollected(item=child)\n",
    ),
    Mutation(
        "whole-group selection: a collector that reported collected again for the check",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "        collector = self._that_reported(collector)\n"
        '        again = self.__dict__.setdefault("_again", set())\n'
        "        if self.reported(collector) and id(collector) not in again and len(again) < 100:  # else the loops of the check may not end\n"
        "            again.add(id(collector))\n"
        "            return collect_one_node(collector).result\n",
    ),
    Mutation(
        "whole-group selection: a collector that another object of it reported collected again (--keep-duplicates)",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "",
    ),
    Mutation(
        "whole-group selection: a collector taken for one that has not reported where another object of it has, so that what asks in it is missed (open item 28)",
        "plugin.py",
        "        return id(self._that_reported(collector)) in self._children\n",
        "        return id(collector) in self._children\n",
    ),
    Mutation(
        "whole-group selection: a collector that another object of it reported has no children, so its tests are missed (open item 28)",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "        one, collector = collector, self._that_reported(collector)\n"
        "        if collector is not one:\n"
        "            return []\n",
    ),
    Mutation(
        "whole-group selection: a collector that other objects of it reported counts with the first of them, not the last (open item 28)",
        "plugin.py",
        "        self._last[self.place(collector)] = collector\n",
        "        self._last.setdefault(self.place(collector), collector)\n",
    ),
    Mutation(
        "whole-group selection: a collector that other objects of it reported counts with the children of all of them, not of the last alone (open item 28)",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "        one, collector = collector, self._that_reported(collector)\n"
        "        if collector is not one:\n"
        "            others = [node for node in self._reported[one.nodeid] if self.place(node) == self.place(one)]\n"
        "            return [child for node in others for child in self._children[id(node)]]\n",
    ),
    Mutation(
        "whole-group selection: another object of a collector looked for by its type as well, so that one whose type a hook makes anew is collected again (open item 28)",
        "plugin.py",
        "        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)\n",
        "        if id(collector) in self._children:\n"
        "            return collector\n"
        "        other = self._last.get(self.place(collector), collector)\n"
        "        return other if type(other) is type(collector) else collector\n",
    ),
    Mutation(
        "whole-group selection: only a class or a module counts with the report of another object of it (open item 28)",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "        one, collector = collector, self._that_reported(collector)\n"
        "        if collector is not one and not isinstance(collector, (pytest.Class, pytest.Module)):\n"
        "            return []\n",
    ),
    Mutation(
        "whole-group selection: a collector counts with the tests directly in another object of it, not with those of the collectors in it (open item 28)",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "        one, collector = collector, self._that_reported(collector)\n"
        "        if collector is not one:\n"
        "            return [child for child in self.children(collector) if isinstance(child, pytest.Item)]\n",
    ),
    Mutation(
        "whole-group selection: a collector in one that a plugin makes in a class does not count with the report of another object of it (open item 28)",
        "plugin.py",
        "        collector = self._that_reported(collector)\n",
        "        one, collector = collector, self._that_reported(collector)\n"
        "        if collector is not one and isinstance(collector.parent.parent, pytest.Class):\n"
        "            return []\n",
    ),
    Mutation(
        "whole-group selection: a collector whose node id the report of another collector has not collected, so its tests are missed (open item 28)",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        "                if self._reported.get(collector.nodeid):\n"
        "                    self._children[id(collector)] = []\n"
        "                    return []\n"
        "                report = collect_one_node(collector)\n",
    ),
    Mutation(
        "whole-group selection: a collector with the node id of one around it not collected, so its tests are missed (open item 28)",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        "                if collector.nodeid in {node.nodeid for node in collector.listchain()[:-1]}:\n"
        "                    self._children[id(collector)] = []\n"
        "                    return []\n"
        "                report = collect_one_node(collector)\n",
    ),
    Mutation(
        "whole-group selection: a collector around the class of a selected test that fails to collect for the check passed over (open item 28)",
        "plugin.py",
        "                        self.children(node)  # also one that reported: where it failed to collect here, its error comes again\n",
        "                        try:\n"
        "                            self.children(node)\n"
        "                        except pytest.UsageError:\n"
        "                            pass\n",
    ),
    Mutation(
        "whole-group selection: a collector around the class of a selected test that failed to collect for the check taken for one without tests at a later end of the collection or in a later collection of the session (open item 28)",
        "plugin.py",
        "                        self.children(node)  # also one that reported: where it failed to collect here, its error comes again\n",
        "                        if not self.reported(node):\n"
        "                            self.children(node)\n",
    ),
    Mutation(
        "whole-group selection: what is around the first selected class or module alone collected for the check (open item 28)",
        "plugin.py",
        "        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]\n",
        "        around = [one for node in nodes[:1] for one in node.listchain() if not _of_directory(one)]\n",
    ),
    Mutation(
        "whole-group selection: what is around the last selected class or module alone collected for the check (open item 28)",
        "plugin.py",
        "        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]\n",
        "        around = [one for node in nodes[-1:] for one in node.listchain() if not _of_directory(one)]\n",
    ),
    Mutation(
        "whole-group selection: several collectors of one name in one report taken for one (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n",
        "            places.append(self._place(child, collector, before[label] if isinstance(child, pytest.Item) else 0))\n",
    ),
    Mutation(
        "whole-group selection: a module numbered among those of its node id, so that it is another where one of its reports lists its doctests as well (open item 28)",
        "plugin.py",
        "            label = _label(child)\n",
        "            label = child.nodeid\n",
    ),
    Mutation(
        "whole-group selection: several tests of one name in one report taken for one (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n",
        "            places.append(self._place(child, collector, before[label] if isinstance(child, pytest.Collector) else 0))\n",
    ),
    Mutation(
        "whole-group selection: the node id and the name of a test read at the end of the collection, not kept from its report, so that a test that a hook gives others is taken for two tests (open item 28)",
        "plugin.py",
        "        return node.__dict__.get(_PLACE) or self._place(node, node.parent, 0)\n",
        "        place = node.__dict__.get(_PLACE) or self._place(node, node.parent, 0)\n"
        "        return (*place[:-1], (_label(node), place[-1][1])) if len(place) > 1 else place\n",
    ),
    Mutation(
        "whole-group selection: a collector numbered among all those in its report, not among those of its name, so that it is collected again where the report of another object of it lists others before it (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n",
        "            places.append(self._place(child, collector, before.total()))\n",
    ),
    Mutation(
        "whole-group selection: the copies that a hook makes of a test or of a class with copy.copy taken for one, since they share its stash (open item 28)",
        "plugin.py",
        "            child.__dict__[_PLACE] = place\n",
        "            place = child.__dict__[_PLACE] = child.stash.setdefault(_PLACE, place)\n",
    ),
    Mutation(
        "whole-group selection: what the arguments name numbered by the report of the session, so that two objects of a file are taken for two files (--keep-duplicates, --pyargs, open item 28)",
        "plugin.py",
        "        if isinstance(collector, pytest.Session):\n"
        "            return\n",
        "        if isinstance(collector, pytest.Session):\n"
        "            for number, child in enumerate(children):\n"
        "                child.__dict__[_PLACE] = self._place(child, collector, number)\n"
        "            return\n",
    ),
    Mutation(
        "whole-group selection: the tests of one name that a hook gives in place of a class, each in an object of the class of its own, taken for one (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n"
        "            before[label] += 1\n",
        "            places.append(self._place(child, collector, before[id(child.parent), label]))\n"
        "            before[id(child.parent), label] += 1\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the report of another collector missed (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return nodes if kind == "class" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: of the tests that a hook gives in place of a class, each in an object of the class of its own, only that of the selected test's object counts (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return [*nodes, *(one for one in given if one.getparent(pytest.Class) in of_selected)] if kind == "class" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: the tests that a hook gives beside their class taken for all of the class (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return given or nodes if kind == "class" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: a class missed that only the report of a collector without one can list, where a hook gives a test of it beside the class around it (open item 28)",
        "plugin.py",
        "            for nodeid in dict.fromkeys(one.nodeid for one in around):\n"
        "                for node in self._known(nodeid):\n",
        "            for nodeid in dict.fromkeys(one.nodeid for one in around):\n"
        "                for node in []:\n",
    ),
    Mutation(
        "whole-group selection: what the report of one collector around a selected test lists of the next left for a later look, after the class itself is collected (open item 28)",
        "plugin.py",
        "        reports = -1\n"
        "        while reports < self.reports():  # the report of one can list another\n"
        "            reports = self.reports()\n"
        "            for nodeid in dict.fromkeys(one.nodeid for one in around):\n"
        "                for node in self._known(nodeid):\n"
        "                    if _file(node) in files and not _of_directory(node):\n"
        "                        self.children(node)  # also one that reported: where it failed to collect here, its error comes again\n",
        "        known = [node for nodeid in dict.fromkeys(one.nodeid for one in around) for node in self._known(nodeid)]\n"
        "        for node in known:\n"
        "            if _file(node) in files and not _of_directory(node):\n"
        "                self.children(node)  # also one that reported: where it failed to collect here, its error comes again\n",
    ),
    Mutation(
        "whole-group selection: a collector with a node id that stands twice around a selected test, for its file and for a copy there, left for a later look (open item 28)",
        "plugin.py",
        "        while reports < self.reports():  # the report of one can list another\n",
        "        if reports < self.reports():  # the report of one can list another\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook gives beside its class missed (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return nodes or given if kind == "class" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: a class that a hook gives in the report of another collector taken for one given beside itself, so that every object of it counts (open item 28)",
        "plugin.py",
        "                    if holder is child:\n"
        "                        continue\n",
        "",
    ),
    Mutation(
        "whole-group selection: of the objects of a class to which a hook gives another node id after their reports only the first counts (open item 28)",
        "plugin.py",
        "        like = dict.fromkeys([*self._known(nodes[0].nodeid), *(node for node in nodes if id(node) in self._children)])\n",
        "        like = dict.fromkeys([*self._known(nodes[0].nodeid), *(node for node in nodes[:1] if id(node) in self._children)])\n",
    ),
    Mutation(
        "whole-group selection: of several objects of a module only the last and those that hold a selected test read (open item 28)",
        "plugin.py",
        "        return [*self._reported.get(nodeid, []), ",
        "        return [*{self.place(one): one for one in self._reported.get(nodeid, [])}.values(), ",
    ),
    Mutation(
        "whole-group selection: a test that a hook gives beside its class known by the class, not by the report that lists it, so that it and one of its name in the class are taken for one (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n",
        "            places.append(self._place(child, child.parent, before[label]))\n",
    ),
    Mutation(
        "whole-group selection: the tests of one name that a hook gives beside their class taken for one (open item 28)",
        "plugin.py",
        "            places.append(self._place(child, collector, before[label]))\n",
        "            places.append(self._place(child, collector, before[label] if child.parent is collector else 0))\n",
    ),
    Mutation(
        "whole-group selection: a class whose tests a hook gives in its place has every test of the report (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        "                        items = {self.place(one): one for one in children if isinstance(one, pytest.Item)}\n"
        '                        self._given[kind].setdefault(holder.nodeid, {}).update(items if kind == "class" else {place: child})\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the report of another collector noted for the first such class only (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        '                        if kind == "module" or set(self._given[kind]) <= {holder.nodeid}:\n'
        "                            self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the report of another collector noted only where that lists no collector (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        '                        if kind == "module" or not any(isinstance(one, pytest.Collector) for one in children):\n'
        "                            self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of another collector noted for the first such module only (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        '                        if kind == "class" or set(self._given[kind]) <= {holder.nodeid}:\n'
        "                            self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
    ),
    Mutation(
        "whole-group selection: a directory that a hook makes in a module or a class and gives in another report counted, so that the run ends with an internal error (open item 28)",
        "plugin.py",
        "        given = [one for place, one in given if len(place) > 1 and self._in_the_run(self._last[place[:-1]])]\n",
        "        given = [one for place, one in given if self._in_the_run(self._last[place[:-1]])]\n",
    ),
    Mutation(
        "whole-group selection: a directory that a hook gives in place of a class does not say which tests the class has, so that every run is refused (open item 28)",
        "plugin.py",
        "                    if holder is child:\n",
        "                    if holder is child or isinstance(child, pytest.Directory):\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook gives in the report of the directory noted for its class alone, not for its module as well (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n"
        "                        break\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the report of another class missed (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        '                    if kind not in around or kind == "module" and _in_file(holder) != around[kind]:\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the report of another class of the same name missed (open item 28)",
        "plugin.py",
        "    return node.nodeid, _file(node)\n",
        "    return node.name, _file(node)\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of another module missed (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        '                    if kind not in around or kind == "class" and _in_file(holder) != around[kind]:\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of a class of another module missed (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        '                    if not (kind == "module" and isinstance(collector, pytest.Class)) and _in_file(holder) != around.get(kind):\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class or a module in the report of a class or a file inside it missed (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        "                    if _in_file(holder) not in {_in_file(one) for one in collector.listchain()}:\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook gives in the report of its own module, in another object of the module, taken for one given beside the module, so that the error does not name the module (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        "                    if holder is not collectors_of_groups(collector).get(kind):\n",
    ),
    Mutation(
        "whole-group selection: a test that a collector in its class gives taken for one given beside the class, so that the error names the file, not the class (open item 28)",
        "plugin.py",
        "                around = {kind: _in_file(holder) for kind, holder in collectors_of_groups(collector).items()}\n",
        '                around = {kind: _in_file(holder) for kind, holder in collectors_of_groups(collector).items() if kind == "module"}\n',
    ),
    Mutation(
        "whole-group selection: a test that a hook gives in the report of its class in a copy of the file missed (open item 28)",
        "plugin.py",
        "                    if _in_file(holder) != around.get(kind):\n",
        '                    if holder.nodeid != around.get(kind, ("",))[0]:\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in a copy of the file, in place of the class there, taken for all of it in the file itself (open item 28)",
        "plugin.py",
        "        if not {*map(_typed, holder.listchain())}.isdisjoint(map(_typed, in_file)):\n",
        "        if not {*(one.nodeid for one in holder.listchain())}.isdisjoint(one.nodeid for one in way):\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives in place of a module in a directory below the first not taken for all of it, so that a run of all of it is refused (open item 28)",
        "plugin.py",
        "            return collector if _directory(collector) == _directory(holder) else None\n",
        "            return collector if _directory(collector) == _directory(holder) == collector.config.rootpath else None\n",
    ),
    Mutation(
        "whole-group selection: a class that a hook gives in place of its module not taken for all of the module, so that a run of all of it is refused (open item 28)",
        "plugin.py",
        "                    through = self._through(collector, holder)\n",
        "                    through = self._through(collector, holder) if isinstance(child, pytest.Item) else None\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives in place of a module not taken for all of it once one gives a test of it in another file (open item 28)",
        "plugin.py",
        "                    if through is not None:\n"
        "                        self._told.setdefault(_typed(holder), {})[id(through)] = through\n",
        "                    if through is None:\n"
        "                        self._told.pop(_typed(holder), None)\n"
        "                    else:\n"
        "                        self._told.setdefault(_typed(holder), {})[id(through)] = through\n",
    ),
    Mutation(
        "whole-group selection: what a class in no file lists of one file there taken to say which tests another file there has, so that a part of that one passes (open item 28)",
        "plugin.py",
        "        in_file = [one for one in way if one is collector or _file(one) == _file(holder)]\n",
        "        in_file = way\n",
    ),
    Mutation(
        "whole-group selection: what the collector of a plugin for a file lists of a module that it makes not taken for all of that module, since it is not around it (open item 28)",
        "plugin.py",
        "                    through = self._through(collector, holder)\n",
        "                    through = self._through(collector, holder) if collector in holder.listchain() or not isinstance(collector, pytest.File) else None\n",
    ),
    Mutation(
        "whole-group selection: a class that its module does not list taken itself where the last selected test is in an earlier object of the class that a hook gives (open item 28)",
        "plugin.py",
        "            elsewhere = any(_file(one) == _file(holder) for one in given)\n",
        "            elsewhere = any(holder in one.listchain() for one in given)\n",
    ),
    Mutation(
        "whole-group selection: a class that its module does not list taken itself where a hook gives its tests in a copy of the file as well (open item 28)",
        "plugin.py",
        "            elsewhere = any(_file(one) == _file(holder) for one in given)\n",
        "            elsewhere = bool(given) and all(_file(one) == _file(holder) for one in given)\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of another directory taken for all of it (open item 28)",
        "plugin.py",
        "            return collector if _directory(collector) == _directory(holder) else None\n",
        "            return collector\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of a directory that it makes the parent of the module taken for all of it (open item 28)",
        "plugin.py",
        "            return collector if _directory(collector) == _directory(holder) else None\n",
        "            return collector if collector in holder.listchain() else None\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module in the report of a directory above its own taken for all of it (open item 28)",
        "plugin.py",
        "            return collector if _directory(collector) == _directory(holder) else None\n",
        "            return collector if _directory(holder).is_relative_to(collector.path) else None\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the reports that a run has of its file taken for all of it, though another collector there can list more (open item 28)",
        "plugin.py",
        "                    if _file(one) is not None:  # any other collector in the file can list more\n",
        "                    if self.reports() < 0:\n",
    ),
    Mutation(
        "whole-group selection: a collector in another one of the file not collected, so that the tests of the class that it has are not found (open item 28)",
        "plugin.py",
        "                self._collect_in(child, read)\n",
        "                self.children(child)\n",
    ),
    Mutation(
        "whole-group selection: a class not collected where it can have a test of another class of the file, of which a hook gives one in the module (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and not isinstance(child, pytest.Class) and id(child) not in read:\n",
    ),
    Mutation(
        "whole-group selection: a directory in a file collected for the tests that a hook gives of a class in the file (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and id(child) not in read:\n",
    ),
    Mutation(
        "whole-group selection: a section of a file with the path of a directory taken for a directory, so that a part passes that leaves out a test in it (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and not os.path.isdir(child.path) and id(child) not in read:\n",
    ),
    Mutation(
        "whole-group selection: a directory in a file told by its class alone, so that one that a project collects with a collector of its own is collected for the check (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector) and not _of_directory(child) and id(child) not in read:\n",
        "            if isinstance(child, pytest.Collector) and not isinstance(child, pytest.Directory) and id(child) not in read:\n",
    ),
    Mutation(
        "whole-group selection: what is in the directory of a file collected where the report of that directory has tests in place of the file (open item 28)",
        "plugin.py",
        "                    if _file(one) is not None:  # any other collector in the file can list more\n",
        "                    if True:\n",
    ),
    Mutation(
        "whole-group selection: only the first collector of the selected tests asked for the sections into which a project sorts the tests of a file, so that a part passes beside a doctest (open item 28)",
        "plugin.py",
        "            for typed in dict.fromkeys(map(_typed, nodes)):\n",
        "            for typed in dict.fromkeys(map(_typed, nodes[:1])):\n",
    ),
    Mutation(
        "whole-group selection: of two collectors of a project that sort the tests of a file into sections only the first searched for more of them, so that a part passes (open item 28)",
        "plugin.py",
        "                for one in [*self._told.get(typed, {}).values()]:\n",
        "                for one in [*self._told.get(typed, {}).values()][:1]:\n",
    ),
    Mutation(
        "whole-group selection: of two collectors of a project that sort the tests of a file into sections only the last searched for more of them, so that a part passes (open item 28)",
        "plugin.py",
        "                for one in [*self._told.get(typed, {}).values()]:\n",
        "                for one in [*self._told.get(typed, {}).values()][-1:]:\n",
    ),
    Mutation(
        "whole-group selection: the other sections of a file collected for a class that stands whole in one of them, so that the error of another section ends a run of the class (open item 28)",
        "plugin.py",
        "            for typed in dict.fromkeys(map(_typed, nodes)):\n",
        "            for typed in dict.fromkeys(map(_typed, around)):\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class, or of the doctests of a file, taken for all of the module with that node id (open item 28)",
        "plugin.py",
        "            told = any(map(self._in_the_run, self._told.get(typed, {}).values()))\n",
        "            told = any(self._in_the_run(one) for key, tellers in self._told.items() if (key[0] if isinstance(key[0], str) else key[0][0], key[1]) == _in_file(holder) for one in tellers.values())\n",
    ),
    Mutation(
        "whole-group selection: a module that the module class of a project wraps taken itself, so that every run of it is refused where that one leaves out a test (open item 28)",
        "plugin.py",
        "                    through = self._through(collector, holder)\n",
        "                    through = self._through(collector, holder) if _in_file(holder) != around.get(kind) else None\n",
    ),
    Mutation(
        "whole-group selection: a module that the module class of a project wraps taken itself where a collector in that one lists its tests (open item 28)",
        "plugin.py",
        "        way = [collector, *self._way(collector)]\n",
        "        way = [collector]\n",
    ),
    Mutation(
        "whole-group selection: a class of a module that the module class of a project wraps taken itself where a collector in that one lists its tests (open item 28)",
        "plugin.py",
        "                    through = self._through(collector, holder)\n",
        '                    through = self._through(collector, holder) if kind == "module" or _in_file(collector) in map(_in_file, holder.listchain()) else None\n',
    ),
    Mutation(
        "whole-group selection: a module that the module class of a project wraps taken itself where a collector of that one has the directory as its parent (open item 28)",
        "plugin.py",
        "        way = [collector, *self._way(collector)]\n",
        "        way = [collector, *[one for one in collector.listchain()[-2::-1] if not _of_directory(one)]]\n",
    ),
    Mutation(
        "whole-group selection: a module that the module class of a project wraps taken itself where a collector in a collector of that one lists its tests (open item 28)",
        "plugin.py",
        "        way = [collector, *self._way(collector)]\n",
        "        way = [collector, *self._way(collector)[:1]]\n",
    ),
    Mutation(
        "whole-group selection: what the collector lists that a hook gives in the report of another file taken for all of the module or the class around it (open item 28)",
        "plugin.py",
        "                    through = self._through(collector, holder)\n",
        "                    through = self._through(collector, holder) or (collector if _in_file(holder) == around.get(kind) else None)\n",
    ),
    Mutation(
        "whole-group selection: what a collector with the node id of a class lists that a hook gives in the report of another file taken for all of the class (open item 28)",
        "plugin.py",
        "return _label(node) if isinstance(node, pytest.File) else (node.nodeid, isinstance(node, pytest.Class)), _file(node)\n",
        "return _label(node) if isinstance(node, pytest.File) else node.nodeid, _file(node)\n",
    ),
    Mutation(
        "whole-group selection: a module in whose place a hook gives a collector that is no pytest.File taken itself, so that every run of it is refused (open item 28)",
        "plugin.py",
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        return None\n",
    ),
    Mutation(
        "whole-group selection: what a collector in a module lists that a hook gives in the report of a directory taken for all of the module, whose path it has (open item 28)",
        "plugin.py",
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
        "        if file is None or directory is None or _directory(directory) != _directory(first):\n",
    ),
    Mutation(
        "whole-group selection: what a collector with the path of a file lists that a hook adds at the end taken for all of the module (open item 28)",
        "plugin.py",
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
        "        if file is None or first is not _collector_of_file(first) or directory is not None and _directory(directory) != _directory(first):\n",
    ),
    Mutation(
        "whole-group selection: what a collector with the path of a file lists that a hook gives in the report of another file taken for all of the module (open item 28)",
        "plugin.py",
        "        first, file = way[-1], _collector_of_file(holder)\n"
        "        directory = self._lister(first)\n"
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n"
        "            return None\n"
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        file = _collector_of_file(holder)\n"
        "        found = [one for one in way if file is not None and one.path == file.path]\n"
        "        return found[0] if found and found[0] is _collector_of_file(found[0]) and self._in_a_report(found[0]) else None\n",
    ),
    Mutation(
        "whole-group selection: what a collector with the path of a file lists that a hook gives in the report of another directory taken for all of the module (open item 28)",
        "plugin.py",
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
        "        if file is None or first is not _collector_of_file(first) or directory is None:\n",
    ),
    Mutation(
        "whole-group selection: a module in whose place a hook gives a collector with a node id of its own taken itself, so that every run of it is refused (open item 28)",
        "plugin.py",
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        return first if first.nodeid == file.nodeid else None\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a collector in place of a module not taken for the path of the module, so that every run is refused (open item 28)",
        "plugin.py",
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        return first if first.path == file.path or first.nodeid == file.nodeid else None\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of the collector of a directory not taken for the path of the directory, so that a run of all that it gives is refused (open item 28)",
        "plugin.py",
        "            return collector if _directory(collector) == _directory(holder) else None\n",
        "            return collector if collector.path == _directory(holder) else None\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of the collector around one in place of a module not taken for the path of its directory, so that every run is refused (open item 28)",
        "plugin.py",
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
        "        if file is None or first is not _collector_of_file(first) or directory is None or directory.path != _directory(first):\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a collector in place of a module ends the run with a crash where the directory of the module is asked for (open item 28)",
        "plugin.py",
        "    return Path(node.path) if file is None else Path(file.path).parent\n",
        "    return Path(node.path) if file is None else file.path.parent\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of the collector of a directory kept as it is, so that a run of all that it gives of a module is refused (open item 28)",
        "plugin.py",
        "    return Path(node.path) if file is None else Path(file.path).parent\n",
        "    return node.path if file is None else Path(file.path).parent\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a collector in place of a module ends the run with a crash where the collector of its file is asked for (open item 28)",
        "plugin.py",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not one.path.is_dir():\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of the collector of a directory ends the run with a crash (open item 28)",
        "plugin.py",
        "    return not isinstance(node, pytest.File) and str(node.path) != str(node.parent.path) and os.path.isdir(node.path)\n",
        "    return not isinstance(node, pytest.File) and str(node.path) != str(node.parent.path) and node.path.is_dir()\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a class in no file taken for that of a directory below, so that a run that leaves out a test of another class passes (open item 28)",
        "plugin.py",
        "    return not isinstance(node, pytest.File) and str(node.path) != str(node.parent.path) and os.path.isdir(node.path)\n",
        "    return not isinstance(node, pytest.File) and node.path != node.parent.path and os.path.isdir(node.path)\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a file whose tests a hook adds at the end ends the run with a crash (open item 28)",
        "plugin.py",
        "            return (_directory(node), (_label(node), number))\n",
        "            return (node.path.parent, (_label(node), number))\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a file ends a run that leaves out a test with a crash (open item 28)",
        "plugin.py",
        "            by = Path(first.path) if whole and isinstance(first, pytest.File) else path  # of several files that include it, one will do\n",
        "            by = first.path if whole and isinstance(first, pytest.File) else path  # of several files that include it, one will do\n",
    ),
    Mutation(
        "whole-group selection: a str as the path of a file ends a run that leaves out a test with a crash where the error looks for the path of the command (open item 28)",
        "classify.py",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and one.path.exists():\n",
        "        if isinstance(one, pytest.File) and one.path.exists():\n",
    ),
    Mutation(
        "whole-group selection: a module that a plugin writes in another directory taken itself where a collector with its node id stands in place of it (open item 28)",
        "plugin.py",
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        return first if Path(first.path) == Path(file.path) else None\n",
    ),
    Mutation(
        "whole-group selection: a module that a plugin writes in another directory taken itself, since the collector in its place is not in the report of that one (open item 28)",
        "plugin.py",
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
        "        if file is None or first is not _collector_of_file(first) or directory is None or directory.path != _directory(holder):\n",
    ),
    Mutation(
        "whole-group selection: what a collector lists that a hook gives in place of a file taken for all of a file of the same name in another directory (open item 28)",
        "plugin.py",
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        return first if first.path.name == file.path.name or first.nodeid == file.nodeid else None\n",
    ),
    Mutation(
        "whole-group selection: the module in a file of a plugin taken itself where a collector stands in place of that file, which has another path (open item 28)",
        "plugin.py",
        "        return first if Path(first.path) == Path(file.path) or first.nodeid == file.nodeid else None\n",
        "        return first if first.path == holder.path or first.nodeid == file.nodeid else None\n",
    ),
    Mutation(
        "whole-group selection: a module in whose place a hook gives a file of a plugin, or a module class, with a node id of its own taken itself (open item 28)",
        "plugin.py",
        "        if file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
        "        if (isinstance(first, pytest.File) and first.nodeid != (file or first).nodeid) or file is None or first is not _collector_of_file(first) or directory is None or _directory(directory) != _directory(first):\n",
    ),
    Mutation(
        "whole-group selection: a module taken itself where a hook gives a collector in place of it in whose reports others with the directory as their parent have its tests (open item 28)",
        "plugin.py",
        "        first, file = way[-1], _collector_of_file(holder)\n",
        "        first, file = collector.listchain()[-1 if _collector_of_file(collector) is None else collector.listchain().index(_collector_of_file(collector))], _collector_of_file(holder)\n",
    ),
    Mutation(
        "whole-group selection: a collector taken for the outermost of the file on the way to it, so that another one there is not collected, which has tests of the class (open item 28)",
        "plugin.py",
        "            return in_file[-1]\n",
        "            return in_file[0]\n",
    ),
    Mutation(
        "whole-group selection: a module taken itself where a class around it in no file has the tests in place of it, so that every run of it is refused (open item 28)",
        "plugin.py",
        "        in_file = [one for one in way if one is collector or _file(one) == _file(holder)]\n",
        "        in_file = [one for one in way if _file(one) == _file(holder)]\n",
    ),
    Mutation(
        "whole-group selection: a section of a file that makes the class of its tests itself taken for the outermost collector around them, so that a part of the class passes (open item 28)",
        "plugin.py",
        "        in_file = [one for one in way if one is collector or _file(one) == _file(holder)]\n",
        "        in_file = [one for one in way if one is collector]\n",
    ),
    Mutation(
        "whole-group selection: a module that the module class of a project wraps taken itself where a hook gives a test of it in another file (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        "            wraps = elsewhere and any(isinstance(one, pytest.Module) for one in nodes)\n"
        "            if typed not in listed and (wraps or not told) and not (own and elsewhere):\n",
    ),
    Mutation(
        "whole-group selection: a collector that a plugin makes in a class and that a hook gives in the report of the module missed (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        '                        if isinstance(child, pytest.Item) or kind == "module":\n'
        "                            self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
    ),
    Mutation(
        "whole-group selection: a collector in a module that a hook gives in the report of the directory missed (open item 28)",
        "plugin.py",
        "                        self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
        '                        if isinstance(child, pytest.Item) or kind == "class":\n'
        "                            self._given[kind].setdefault(holder.nodeid, {})[place] = child\n",
    ),
    Mutation(
        "whole-group selection: the tests that a hook gives beside their class named before those of the report of the class (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return [*given, *nodes] if kind == "class" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: the tests that a hook gives of a class in the report of another collector named in the reverse order (open item 28)",
        "plugin.py",
        "        return [*nodes, *given]\n",
        '        return [*nodes, *reversed(given)] if kind == "class" else [*nodes, *given]\n',
    ),
    Mutation(
        "whole-group selection: only the collector right around the class of a selected test collected to find the classes of the group, not those above it (open item 28)",
        "plugin.py",
        "        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]\n",
        "        around = [one for node in nodes for one in node.listchain()[-2:] if not _of_directory(one)]\n",
    ),
    Mutation(
        "whole-group selection: a module or a class of the group in a collector with its own node id missed, where the arguments name another (open item 28)",
        "plugin.py",
        "        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]\n",
        "        around = [one for node in nodes for one in node.listchain()[:-1] if not _of_directory(one)]\n",
    ),
    Mutation(
        "whole-group selection: of the collectors with the node id of one around the class of a selected test, only the first collected to find the classes of the group (open item 28)",
        "plugin.py",
        "            for node in self._known(nodeid):\n",
        "            for node in self._known(nodeid)[:1]:\n",
    ),
    Mutation(
        "whole-group selection: the collectors around a class collected once, so that one is missed that only the report of another lists (open item 28)",
        "classify.py",
        "                collection.collect_around(classes)\n",
        '                if not hasattr(classes[0], "_around"):\n'
        "                    classes[0]._around = collection.collect_around(classes)\n",
    ),
    Mutation(
        "whole-group selection: a class of the group missed to which only a collector in the class leads that is collected for the check (open item 28)",
        "classify.py",
        "                collection.collect_around(classes)\n"
        "                for node in collection.of_class(classes):\n"
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                before = -1\n"
        "                while before < collection.reports():\n"
        "                    before = collection.reports()\n"
        "                    collection.collect_around(classes)\n"
        "                for node in collection.of_class(classes):\n"
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n'
        "                reports = collection.reports()\n",
    ),
    Mutation(
        "whole-group selection: of the files of the selected tests of a group only that of the first searched for what is around their classes (open item 28)",
        "plugin.py",
        "        files = {_file(one) for one in around}  # None for a class that a plugin makes in no file, which can have the file in it\n",
        "        files = {_file(one) for one in nodes[0].listchain() if one in around}\n",
    ),
    Mutation(
        "whole-group selection: of the files of the selected tests of a group only that of the last searched for what is around their classes (open item 28)",
        "plugin.py",
        "        files = {_file(one) for one in around}  # None for a class that a plugin makes in no file, which can have the file in it\n",
        "        files = {_file(one) for one in nodes[-1].listchain() if one in around}\n",
    ),
    Mutation(
        "whole-group selection: a collector that a plugin makes in no file not collected for the check of a file in it (open item 28)",
        "plugin.py",
        "        files = {_file(one) for one in around}  # None for a class that a plugin makes in no file, which can have the file in it\n",
        "        files = {_file(node) for node in nodes}\n",
    ),
    Mutation(
        "whole-group selection: a collector in no file with the node id of the module of a selected test collected for the check (open item 28)",
        "plugin.py",
        "        files = {_file(one) for one in around}",
        "        files = {None, *(_file(one) for one in around)}",
    ),
    Mutation(
        "whole-group selection: the file itself collected for the check of the copy that another file includes (open item 28)",
        "plugin.py",
        "        files = {_file(one) for one in around}  # None for a class that a plugin makes in no file, which can have the file in it\n",
        "        files = {None, *(one.nodeid for one in around if isinstance(one, pytest.File))}\n",
    ),
    Mutation(
        "whole-group selection: a class missed in a collector that a plugin makes of a file and that is no pytest.File, where the arguments name another there (open item 28)",
        "plugin.py",
        "        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]\n",
        "        around = [one for node in nodes for one in node.listchain() if one.getparent(pytest.File) is not None]\n",
    ),
    Mutation(
        "whole-group selection: a collector with no file above it and the node id of the directory of a selected test collected for the check (open item 28)",
        "plugin.py",
        "        around = [one for node in nodes for one in node.listchain() if not _of_directory(one)]\n",
        "        around = [one for node in nodes for one in node.listchain()]\n",
    ),
    Mutation(
        "whole-group selection: a file that a plugin collects in one of the same name taken for that one (open item 28)",
        "plugin.py",
        "    return None if file is None else file.nodeid\n",
        "    return None if file is None else file.name\n",
    ),
    Mutation(
        "whole-group selection: a file whose collector is no pytest.File taken for none, and a copy of another file in it for that file (open item 28)",
        "plugin.py",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n"
        "            return one\n",
        "",
    ),
    Mutation(
        "whole-group selection: a test with a path of its own in a class in no file taken for one of the file of that path (open item 28)",
        "plugin.py",
        "if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
        "if not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
    ),
    Mutation(
        "whole-group selection: a directory that a plugin collects with a collector that is no pytest.Directory taken for a file (open item 28)",
        "plugin.py",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n"
        "            return one\n",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)):\n"
        "            return one\n",
    ),
    Mutation(
        "whole-group selection: a pytest.Directory whose path is that of a file, such as an archive, taken for a file (open item 28)",
        "plugin.py",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
        "        if isinstance(one, pytest.Collector) and not os.path.isdir(one.path):\n",
    ),
    Mutation(
        "whole-group selection: a file in a collector that has the path of the directory around it taken for another than the file itself (open item 28)",
        "plugin.py",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
        "        if isinstance(one, pytest.Collector) and not _of_directory(one):\n",
    ),
    Mutation(
        "whole-group selection: a directory that a plugin collects as a pytest.File taken for no file, so that every run is refused where it leaves out a test of a module (open item 28)",
        "plugin.py",
        "        if isinstance(one, pytest.File):\n"
        "            return one\n"
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
        "        if isinstance(one, pytest.Collector) and not isinstance(one, (pytest.Session, pytest.Directory)) and not os.path.isdir(one.path):\n",
    ),
    Mutation(
        "whole-group selection: a collector in a directory that has the path of that directory, as a class that a plugin makes in no file, taken for a directory (open item 28)",
        "plugin.py",
        "    return not isinstance(node, pytest.File) and str(node.path) != str(node.parent.path) and os.path.isdir(node.path)\n",
        "    return not isinstance(node, pytest.File) and os.path.isdir(node.path)\n",
    ),
    Mutation(
        "whole-group selection: a directory that a plugin collects as a file taken for one that the check does not collect (open item 28)",
        "plugin.py",
        "    return not isinstance(node, pytest.File) and str(node.path) != str(node.parent.path) and os.path.isdir(node.path)\n",
        "    return str(node.path) != str(node.parent.path) and os.path.isdir(node.path)\n",
    ),
    Mutation(
        "whole-group selection: a file of a plugin that --pyargs names not taken for the one that its path names (open item 28)",
        "plugin.py",
        "        if isinstance(node, pytest.File) and isinstance(around, pytest.Session):  # of a module in no package, with --pyargs\n",
        "        if isinstance(node, pytest.Module) and isinstance(around, pytest.Session):\n",
    ),
    Mutation(
        "whole-group selection: two files whose collectors are no pytest.File taken for two copies of one file (open item 28)",
        "plugin.py",
        "    file = node.getparent(pytest.File) or _collector_of_file(node)\n",
        "    file = node.getparent(pytest.File)\n",
    ),
    Mutation(
        "whole-group selection: the directories above the file of a group collected for the check, where pytest did not collect them (--pyargs) (open item 28)",
        "plugin.py",
        "        reports = -1\n",
        "        for one in [one for node in nodes for one in node.listchain()]:\n"
        "            for other in self._listed.get(one.nodeid, {}).values():\n"
        "                if isinstance(other, pytest.Directory) and id(other) not in self._children:\n"
        "                    collect_one_node(other)\n"
        "        reports = -1\n",
    ),
    Mutation(
        "whole-group selection: the other tests missed of a class that a hook makes for tests that it adds and that no report lists (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        '            if kind == "module" and typed not in listed and not told and not (own and elsewhere):\n',
    ),
    Mutation(
        "whole-group selection: the other tests missed of a module of which a hook adds tests and that the run does not collect (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        '            if kind == "class" and typed not in listed and not told and not (own and elsewhere):\n',
    ),
    Mutation(
        "whole-group selection: a module taken itself as well where a hook gives its tests in its place, so that a run of all of them is refused (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        '            if typed not in listed and (kind == "module" or not told) and not (own and elsewhere):\n',
    ),
    Mutation(
        "whole-group selection: a class taken itself as well where a hook gives its tests in its place, so that a run of all of them is refused (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        '            if typed not in listed and (kind == "class" or not told) and not (own and elsewhere):\n',
    ),
    Mutation(
        "whole-group selection: what a hook gives of a module or a class in the report of another file taken for all of it where no report lists its file (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        "            if typed not in listed and not told and not elsewhere:\n",
    ),
    Mutation(
        "whole-group selection: a class that the report of its module leaves out taken itself where a hook gives a test of it in the report of another file (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        "            if typed not in listed and not told:\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in no file in the report of a file taken for all of it (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is None or any(_typed(one) == _typed(file) for one in self._like([file]))\n",
    ),
    Mutation(
        "whole-group selection: of the collectors of a file only the first asked whether its module, which leaves the class out, is in the run, so that every run with doctests is refused (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file])[:1])\n",
    ),
    Mutation(
        "whole-group selection: of the collectors of a file only the last asked whether its module, which leaves the class out, is in the run, so that every run is refused where a plugin collects the file after it (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file])[-1:])\n",
    ),
    Mutation(
        "whole-group selection: a module that the session collected for a collector in its place counted by its own report, so that every run is refused (open item 28)",
        "plugin.py",
        "        return [one for one in like if self._in_the_run(one)]\n",
        "        return [*like]\n",
    ),
    Mutation(
        "whole-group selection: a module that the session collected for another directory taken for one that the run has, so that a part of it passes there (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._known(file.nodeid))\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in a module that the session collected for the one in its place counted, so that every run is refused (open item 28)",
        "plugin.py",
        "        given = [one for place, one in given if len(place) > 1 and self._in_the_run(self._last[place[:-1]])]\n",
        "        given = [one for _, one in given]\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in a module that the session collected for another directory taken for all of it, so that a part passes (open item 28)",
        "plugin.py",
        "            told = any(map(self._in_the_run, self._told.get(typed, {}).values()))\n",
        "            told = typed in self._told\n",
    ),
    Mutation(
        "whole-group selection: a module in the report of the directory left out where only a collector beside it is named, so that a part of it passes (open item 28)",
        "plugin.py",
        "        place = self.place(self._lister(first) or first)\n",
        "        place = self.place(first)\n",
    ),
    Mutation(
        "whole-group selection: a module in a directory that the session collected for a file counted, so that every run of the tests made anew of it is refused (open item 28)",
        "plugin.py",
        "        place = self.place(self._lister(first) or first)\n",
        "        place = self.place(self._lister(first) or first)\n"
        "        if self._lister(first):\n"
        "            return True\n",
    ),
    Mutation(
        "whole-group selection: a module that the session collected for a hook that adds its tests at the end not found by one in a class of it, so that a part passes (open item 28)",
        "plugin.py",
        "                self._came.update(around[:end] for end in range(1, len(around)))\n",
        "                self._came.add(around[:-1])\n",
    ),
    Mutation(
        "whole-group selection: a directory that the session collected for a hook that adds its tests at the end not found by them, so that a part of a module passes (open item 28)",
        "plugin.py",
        "                self._came.update(around[:end] for end in range(1, len(around)))\n",
        "                self._came.update(around[:end] for end in range(2, len(around)))\n",
    ),
    Mutation(
        "whole-group selection: a class not counted in a module that a file beside it has the session collect, so that a part of the class passes (open item 28)",
        "plugin.py",
        "        first = [collector, *self._way(collector)][-1]\n",
        "        first = collector\n",
    ),
    Mutation(
        "whole-group selection: a module that a collector of a project has the session collect counted, so that every run is refused where that one leaves out a test (open item 28)",
        "plugin.py",
        "        own, self._collection.own = self._collection.own, isinstance(collector, pytest.Session)\n",
        "        own, self._collection.own = self._collection.own, True\n",
    ),
    Mutation(
        "whole-group selection: what a hook has the session collect in a class taken for what pytest itself collects, so that every run is refused where the hook leaves out a test of it (open item 28)",
        "plugin.py",
        "        own, self._collection.own = self._collection.own, isinstance(collector, pytest.Session)\n",
        "        own, self._collection.own = self._collection.own, isinstance(collector, (pytest.Session, pytest.Class))\n",
    ),
    Mutation(
        "whole-group selection: the doctests of a module that no report lists left out where the arguments name a test beside them, so that a part of the module passes (open item 28)",
        "plugin.py",
        "        own, self._collection.own = self._collection.own, isinstance(collector, pytest.Session)\n",
        "        own, self._collection.own = self._collection.own, False\n",
    ),
    Mutation(
        "whole-group selection: the doctests of a module that no report lists left out where a hook drops them without telling pytest, so that a part of the module passes (open item 28)",
        "plugin.py",
        "        self.own = True\n",
        "        self.own = False\n",
    ),
    Mutation(
        "whole-group selection: a module that a collector has the session collect twice counted, as if pytest had come to it the second time (open item 28)",
        "plugin.py",
        "        try:\n"
        "            report = yield\n"
        "            children = report.result\n"
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n"
        "                children = list(children)\n"
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n"
        "        finally:\n"
        "            self._collection.own = own\n",
        "        try:\n"
        "            report = yield\n"
        "            children = report.result\n"
        "            if not isinstance(children, (Sequence, Set, Mapping, MappingView)):  # a generator does what the collector does when it is read\n"
        "                children = list(children)\n"
        "                report.result = iter(children) if isinstance(report.result, Iterator) else children\n"
        "        finally:\n"
        "            self._collection.own = True\n",
    ),
    Mutation(
        "whole-group selection: the doctests of a module that no report lists left out after a module whose collection ended with an exception, so that a part passes (open item 28)",
        "plugin.py",
        "        finally:\n"
        "            self._collection.own = own\n"
        "        self._collection.add(collector, children)\n",
        "        except BaseException:\n"
        "            raise\n"
        "        self._collection.own = own\n"
        "        self._collection.add(collector, children)\n",
    ),
    Mutation(
        "whole-group selection: a module that a hook has the session collect at the end counted, though no test of it is in the run, so that every run is refused (open item 28)",
        "plugin.py",
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n",
        "        return (yield)\n",
    ),
    Mutation(
        "whole-group selection: every collector that reports counted, also one that a collector of a project or a hook has the session collect (open item 28)",
        "plugin.py",
        "        if self.own:\n",
        "        if True:\n",
    ),
    Mutation(
        "whole-group selection: what a collector lists of its own taken for what a hook gives there, so that a class nested in a class that is checked is collected for the check too (open item 28)",
        "plugin.py",
        "            if child.parent is not collector:  # one of its own is of the groups that it is of itself\n",
        "            if True:\n",
    ),
    Mutation(
        "whole-group selection: what the check collects taken for what a hook has the session collect, so that a part of a module passes in a later collection (open item 28)",
        "plugin.py",
        "        self._collection.own = False\n"
        "        try:\n"
        "            return (yield)\n"
        "        finally:\n"
        "            self._collection.own = True\n",
        "        self._collection.own = False\n"
        "        return (yield)\n",
    ),
    Mutation(
        "whole-group selection: a class that the session collected for a hook that adds its tests at the end left out where none of them is selected, so that a part passes (open item 28)",
        "plugin.py",
        "        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Item))\n",
        "        del items\n",
    ),
    Mutation(
        "whole-group selection: of the tests that an option leaves out only the last taken for one to which pytest came, so that a part passes where a class of an earlier file is collected late (open item 28)",
        "plugin.py",
        "        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Item))\n",
        "        self._collection.tests.extend([item for item in items if isinstance(item, pytest.Item)][-1:])\n",
    ),
    Mutation(
        "whole-group selection: what a plugin gives in place of a test that it leaves out taken for a test, so that the run ends with a crash (open item 28)",
        "plugin.py",
        "        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Item))\n",
        "        self._collection.tests.extend(items)\n",
    ),
    Mutation(
        "whole-group selection: of what an option leaves out only the functions counted, so that a run without the doctests that a hook adds at the end passes (open item 28)",
        "plugin.py",
        "        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Item))\n",
        "        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Function))\n",
    ),
    Mutation(
        "whole-group selection: only what the last option leaves out counted, as -m after -k, so that a run without a test that a hook adds at the end passes (open item 28)",
        "plugin.py",
        "        self._collection.tests.extend(item for item in items if isinstance(item, pytest.Item))\n",
        "        self._collection.tests = [item for item in items if isinstance(item, pytest.Item)]\n",
    ),
    Mutation(
        "whole-group selection: a class that the session collected for a hook that adds one of its tests at the end left out where none is deselected, so that a part passes (open item 28)",
        "plugin.py",
        "            self._collection.tests.extend(session.items)\n",
        "",
    ),
    Mutation(
        "whole-group selection: a module told by its type, not by the names of it, so that a class that it leaves out is taken itself where a hook makes the type (open item 28)",
        "plugin.py",
        "return _label(node) if isinstance(node, pytest.File) else (node.nodeid, isinstance(node, pytest.Class)), _file(node)\n",
        "return (node.nodeid, type(node)) if isinstance(node, pytest.File) else (node.nodeid, isinstance(node, pytest.Class)), _file(node)\n",
    ),
    Mutation(
        "whole-group selection: a describe block taken for the file of the class in it, so that the class is taken itself where its module leaves the block out (open item 28)",
        "plugin.py",
        "            file = _collector_of_file(holder)\n",
        "            file = holder.getparent(pytest.File) or _collector_of_file(holder)\n",
    ),
    Mutation(
        "whole-group selection: the module of a class told by its place, so that the class is taken itself where a hook makes the module in another directory (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and self.reported(file)\n",
    ),
    Mutation(
        "whole-group selection: a class that its module does not list taken itself where only the arguments name the file of the module (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._listed.get(file.nodeid, {}).values())\n",
    ),
    Mutation(
        "whole-group selection: what a report lists of a copy of a file in another taken for the module or the class in the file itself (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        "            if not nodes and not told and not (own and elsewhere):\n",
    ),
    Mutation(
        "whole-group selection: a copy of a file that the report of another lists taken for the file itself, so that what a hook gives of it is taken for all (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and any(_label(one) == _label(file) for one in self._like([file]))\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a copy of a file in place of a class or a module taken for all of it in the file itself (open item 28)",
        "plugin.py",
        "            told = any(map(self._in_the_run, self._told.get(typed, {}).values()))\n",
        "            told = any(self._in_the_run(one) for key, tellers in self._told.items() if key[0] == typed[0] for one in tellers.values())\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in a copy of a file taken for what it gives of the class in the file itself, whose module leaves it out (open item 28)",
        "plugin.py",
        "            elsewhere = any(_file(one) == _file(holder) for one in given)\n",
        "            elsewhere = any(given)\n",
    ),
    Mutation(
        "whole-group selection: of what a hook gives of a class only the first asked for its file, so that a run is refused where the first is in a copy of the file (open item 28)",
        "plugin.py",
        "            elsewhere = any(_file(one) == _file(holder) for one in given)\n",
        "            elsewhere = any(_file(one) == _file(holder) for one in given[:1])\n",
    ),
    Mutation(
        "whole-group selection: of the files of the selected tests only the first asked for a module or a class that no report lists (open item 28)",
        "plugin.py",
        "        for typed, holder in {_typed(one): one for one in of_selected}.items():\n",
        "        for typed, holder in list({_typed(one): one for one in of_selected}.items())[:1]:\n",
    ),
    Mutation(
        "whole-group selection: of the files of the selected tests only the last asked for a module or a class that no report lists (open item 28)",
        "plugin.py",
        "        for typed, holder in {_typed(one): one for one in of_selected}.items():\n",
        "        for typed, holder in list({_typed(one): one for one in of_selected}.items())[-1:]:\n",
    ),
    Mutation(
        "whole-group selection: of the collectors of a file with a selected test only the last asked for a module that no report lists, so that its doctests hide it (open item 28)",
        "plugin.py",
        "        for typed, holder in {_typed(one): one for one in of_selected}.items():\n",
        "        for typed, holder in ((_typed(one), one) for one in {_file(one): one for one in of_selected}.values()):\n",
    ),
    Mutation(
        "whole-group selection: the doctests of a file, or the check of a plugin for it, taken for its module, so that what a hook gives of the module is taken for all (open item 28)",
        "plugin.py",
        "            own = file is not None and any(_typed(one) == _typed(file) for one in self._like([file]))\n",
        "            own = file is not None and bool(self._like([file]))\n",
    ),
    Mutation(
        "whole-group selection: the doctests of a file taken for its module where nothing else lists the module, so that its other tests are missed (open item 28)",
        "plugin.py",
        "            if typed not in listed and not told and not (own and elsewhere):\n",
        "            if _file(holder) not in map(_file, nodes) and not told and not (own and elsewhere):\n",
    ),
    Mutation(
        "whole-group selection: a class that a hook makes with the node id of another and with a name of its own taken for one that no report lists, and collected (open item 28)",
        "plugin.py",
        "return _label(node) if isinstance(node, pytest.File) else (node.nodeid, isinstance(node, pytest.Class)), _file(node)\n",
        "return _label(node), _file(node)\n",
    ),
    Mutation(
        "whole-group selection: a module missed that only the report of a collector without one can list, where a plugin gives two collectors the node id of their file (open item 28)",
        "classify.py",
        "                collection.collect_around(modules)\n",
        "",
    ),
    Mutation(
        "whole-group selection: the collectors around a module collected once, so that one is missed that only the report of another lists (open item 28)",
        "classify.py",
        "                collection.collect_around(modules)\n",
        '                if not hasattr(modules[0], "_around"):\n'
        "                    modules[0]._around = collection.collect_around(modules)\n",
    ),
    Mutation(
        "whole-group selection: a group read once to its end, so that a test is missed that only a report lists which the check of a later group collects (open item 28)",
        "classify.py",
        "                collection.collect_around(modules)\n"
        "                for node in collection.of_module(modules):\n"
        '                    tests += [("module", test) for test in _tests(node, key, _in_module, collection)]\n',
        "                before = -1\n"
        "                while before < collection.reports():\n"
        "                    before = collection.reports()\n"
        "                    collection.collect_around(modules)\n"
        '                    found = [("module", test) for node in collection.of_module(modules) for test in _tests(node, key, _in_module, collection)]\n'
        '                tests += modules[0].__dict__.setdefault("_found", found)\n',
    ),
    Mutation(
        "whole-group selection: the groups read twice, not until nothing more is collected (open item 28)",
        "classify.py",
        "    reports = -1\n"
        "    while reports < collection.reports():  # what is collected for one group can list more of it, or of another\n"
        "        reports = collection.reports()\n",
        "    for _ in range(2):\n",
    ),
    Mutation(
        "whole-group selection: the groups read three times, not until nothing more is collected (open item 28)",
        "classify.py",
        "    reports = -1\n"
        "    while reports < collection.reports():  # what is collected for one group can list more of it, or of another\n"
        "        reports = collection.reports()\n",
        "    for _ in range(3):\n",
    ),
    Mutation(
        "whole-group selection: a module that is first listed once the collectors around the others are collected missed (open item 28)",
        "classify.py",
        "                collection.collect_around(modules)\n"
        "                for node in collection.of_module(modules):\n",
        '                before = modules[0].__dict__.setdefault("_before", collection.of_module(modules))\n'
        "                collection.collect_around(modules)\n"
        "                for node in before:\n",
    ),
    Mutation(
        "whole-group selection: a test of a class that a hook gives in the report of the module asks as one directly in the module (open item 28)",
        "classify.py",
        "    for child in (_child(key, one) for one in nodes):\n",
        "    for child in (_child(key, one) and one for one in nodes):\n",
    ),
    Mutation(
        "whole-group selection: the nearest class of a test that a hook gives in the report of the module asks, not the class directly in the module (open item 28)",
        "classify.py",
        "    for child in (_child(key, one) for one in nodes):\n",
        "    for child in (_child(key, one) and (one.parent if isinstance(one.parent, pytest.Class) else one) for one in nodes):\n",
    ),
    Mutation(
        "whole-group selection: a class whose tests a hook gives in its place does not ask for the group of the module (open item 28)",
        "classify.py",
        "    for child in (_child(key, one) for one in nodes):\n",
        "    for child in (one if _child(key, one) is one else None for one in nodes):\n",
    ),
    Mutation(
        "whole-group selection: only a class that a report lists asks for the group of the module (open item 28)",
        "classify.py",
        "        if isinstance(child, pytest.Class):\n"
        "            try:\n",
        "        if isinstance(child, pytest.Class) and collection.listed(child):\n"
        "            try:\n",
    ),
    Mutation(
        "whole-group selection: the tests of a class that a hook gives in the report of the module missed in the group of the module (open item 28)",
        "classify.py",
        "        if inside(child, key):\n",
        "        if inside(child, key) and (inside is _in_class or child.parent is node or not isinstance(node, pytest.Module)):\n",
    ),
    Mutation(
        "whole-group selection: a test of the module that a hook gives in the report of a class missed (open item 28)",
        "classify.py",
        "        if inside(child, key):\n",
        "        if inside(child, key) and (inside is _in_class or child.parent is node or isinstance(node, pytest.Module)):\n",
    ),
    Mutation(
        "whole-group selection: a test of a nested class that a hook gives in the report of the class around it asks as one directly in that (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += [child for child in collection.children(node) if isinstance(child, pytest.Item) or _in_class(child, key)]\n",
    ),
    Mutation(
        "whole-group selection: a test of another class that a hook gives in the report of a class classified with that class (open item 28)",
        "classify.py",
        "        if inside(child, key):\n",
        "        if inside(child, key) or (inside is _in_class and isinstance(child, pytest.Item)):\n",
    ),
    Mutation(
        "whole-group selection: a collector in a class that a hook gives beside it does not ask for the group of the class (open item 28)",
        "classify.py",
        "        if not isinstance(node, pytest.Class):\n"
        "            nodes.append(node)\n",
        "        if isinstance(node, pytest.Item):\n"
        "            nodes.append(node)\n"
        "        elif not isinstance(node, pytest.Class):\n"
        "            continue\n",
    ),
    Mutation(
        "whole-group selection: every test below a collector that a hook gives beside its class classified with that class, those of a class in the collector too (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = _tests(node, key, _in_class if isinstance(node, pytest.Class) else lambda child, key: True, collection)\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: of a collector that a hook gives beside its class only the tests directly in it (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = [node] if isinstance(node, pytest.Item) else _tests(node, key, _in_class, collection) if isinstance(node, pytest.Class) else [one for one in collection.children(node) if isinstance(one, pytest.Item)]\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: a test that a hook gives in the report of a module and that is not below the module asks for the group of the module (open item 28)",
        "classify.py",
        "    for child in (_child(key, one) for one in nodes):\n",
        "    for child in (_child(key, one) or one for one in nodes):\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook gives in the report of a module and that is not below the module classified with the module (open item 28)",
        "classify.py",
        '                    tests += [("module", test) for test in _tests(node, key, _in_module, collection)]\n',
        "                    found = _tests(node, key, lambda child, key: True, collection)\n"
        '                    tests += [("module", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: a collector of another module that a hook gives in the report of a module collected for the check, though its tests do not count (open item 28)",
        "classify.py",
        "        if inside(child, key):\n"
        "            tests += _tests(child, key, inside, collection, read)\n",
        "        if inside(child, key):\n"
        "            tests += _tests(child, key, inside, collection, read)\n"
        "        elif inside is _in_module and isinstance(child, pytest.Collector):\n"
        "            collection.children(child)\n",
    ),
    Mutation(
        "whole-group selection: a test of another module that a hook gives in the report of a module taken for one of the module (open item 28)",
        "classify.py",
        "    if module is None or module.nodeid != key:\n",
        "    if module is None:\n",
    ),
    Mutation(
        "whole-group selection: a module that a plugin makes in a file with one node id taken for what is directly in the module (open item 28)",
        "classify.py",
        "    module = _outermost(node, pytest.Module)\n"
        "    if module is None or module.nodeid != key:\n"
        "        return None\n"
        "    return next((one for one in node.listchain() if one.parent is module), None)\n",
        "    return next((one for one in node.listchain() if one.parent is not None and one.parent.nodeid == key), None)\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a pytest.Module that a plugin makes inside a module, with its node id, asks as if it were directly in the module (open item 28)",
        "classify.py",
        "    module = _outermost(node, pytest.Module)\n"
        "    if module is None or module.nodeid != key:\n"
        "        return None\n"
        "    return next((one for one in node.listchain() if one.parent is module), None)\n",
        "    return next((one for one in reversed(node.listchain()) if isinstance(one.parent, pytest.Module) and one.parent.nodeid == key), None)\n",
    ),
    Mutation(
        "whole-group selection: a file that a plugin collects in a module read with the module (open item 28)",
        "classify.py",
        "    module = _outermost(node, pytest.Module)\n"
        "    if module is None or module.nodeid != key:\n"
        "        return None\n"
        "    return next((one for one in node.listchain() if one.parent is module), None)\n",
        "    module = next((one for one in node.listchain() if isinstance(one, pytest.Module)), None)\n"
        "    if module is None or module.nodeid != key:\n"
        "        return None\n"
        "    return next((one for one in node.listchain() if one.parent is module), None)\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a file that a plugin collects in a module taken for what it gives of that module (open item 28)",
        "classify.py",
        '    holders = {"class": node.getparent(pytest.Class), "module": _outermost(node, pytest.Module)}\n',
        '    holders = {"class": node.getparent(pytest.Class), "module": next((one for one in node.listchain() if isinstance(one, pytest.Module)), None)}\n',
    ),
    Mutation(
        "whole-group selection: a module that a report lists but that has none itself collected to find out whether it asks (open item 28)",
        "classify.py",
        "    if isinstance(node, pytest.Module) and collection.reported(node):\n",
        "    if isinstance(node, pytest.Module):\n",
    ),
    Mutation(
        "whole-group selection: a test that the arguments name taken for one that a hook gives beside its class (open item 28)",
        "plugin.py",
        "        if isinstance(collector, pytest.Session):\n"
        "            return\n",
        "        if isinstance(collector, pytest.Session):\n"
        "            for child in children:\n"
        "                cls = child.getparent(pytest.Class)\n"
        "                if isinstance(child, pytest.Item) and cls is not None:\n"
        '                    self._given["class"].setdefault(cls.nodeid, {})[self.place(child)] = child\n'
        "            return\n",
    ),
    Mutation(
        "whole-group selection: two tests taken for one where only the numbers of their files differ (open item 28)",
        "classify.py",
        "    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = collection.place(test)\n",
        "    def cut(item: pytest.Item) -> object:\n"
        "        path, *levels = collection.place(item)\n"
        "        return (path, *((label, number if index else 0) for index, (label, number) in enumerate(levels)))\n"
        "\n"
        "    places = {cut(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = cut(test)\n",
    ),
    Mutation(
        "whole-group selection: two tests taken for one where only the node ids and names of what is around them differ (open item 28)",
        "classify.py",
        "    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = collection.place(test)\n",
        "    def cut(item: pytest.Item) -> object:\n"
        "        path, *levels = collection.place(item)\n"
        "        return (path, *((label if index in (0, len(levels) - 1) else 0, number) for index, (label, number) in enumerate(levels)))\n"
        "\n"
        "    places = {cut(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = cut(test)\n",
    ),
    Mutation(
        "whole-group selection: two tests taken for one where only the numbers of what is around them differ (open item 28)",
        "classify.py",
        "    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = collection.place(test)\n",
        "    def cut(item: pytest.Item) -> object:\n"
        "        path, *levels = collection.place(item)\n"
        "        return (path, *((label, number if index == len(levels) - 1 else 0) for index, (label, number) in enumerate(levels)))\n"
        "\n"
        "    places = {cut(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = cut(test)\n",
    ),
    Mutation(
        "whole-group selection: two tests taken for one where only what is more than one above them differs (open item 28)",
        "classify.py",
        "    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = collection.place(test)\n",
        "    def cut(item: pytest.Item) -> object:\n"
        "        path, *levels = collection.place(item)\n"
        "        return (path, *levels[-2:])\n"
        "\n"
        "    places = {cut(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = cut(test)\n",
    ),
    Mutation(
        "whole-group selection: two tests taken for one where only the collector right around them differs (open item 28)",
        "classify.py",
        "    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = collection.place(test)\n",
        "    def cut(item: pytest.Item) -> object:\n"
        "        path, *levels = collection.place(item)\n"
        "        return (path, *levels[:-2], *levels[-1:])\n"
        "\n"
        "    places = {cut(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n"
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    left_out = []\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = cut(test)\n",
    ),
    Mutation(
        "whole-group selection: two objects of a collector taken for two collectors where their file has other directories above it (--pyargs, open item 28)",
        "plugin.py",
        "            return (node.path,)\n",
        "            return (*self.place(around), node.path)\n",
    ),
    Mutation(
        "whole-group selection: two objects of a collector taken for two collectors where their file has another name (--pyargs, open item 28)",
        "plugin.py",
        "        return node.nodeid, type(node).__module__, type(node).__qualname__\n",
        "        return node.name, type(node).__module__, type(node).__qualname__\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the node ids and names of what is around them differ (open item 28)",
        "plugin.py",
        "        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)\n",
        "        def cut(node: pytest.Collector) -> object:\n"
        "            path, *levels = self.place(node)\n"
        "            return (path, *((label if index in (0, len(levels) - 1) else 0, number) for index, (label, number) in enumerate(levels)))\n"
        "\n"
        "        same = (node for node in reversed(self._reported.get(collector.nodeid, [])) if cut(node) == cut(collector))\n"
        "        return collector if id(collector) in self._children else next(same, collector)\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the numbers of what is around them differ (open item 28)",
        "plugin.py",
        "        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)\n",
        "        def cut(node: pytest.Collector) -> object:\n"
        "            path, *levels = self.place(node)\n"
        "            return (path, *((label, number if index == len(levels) - 1 else 0) for index, (label, number) in enumerate(levels)))\n"
        "\n"
        "        same = (node for node in reversed(self._reported.get(collector.nodeid, [])) if cut(node) == cut(collector))\n"
        "        return collector if id(collector) in self._children else next(same, collector)\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the numbers of their files differ (open item 28)",
        "plugin.py",
        "        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)\n",
        "        def cut(node: pytest.Collector) -> object:\n"
        "            path, *levels = self.place(node)\n"
        "            return (path, *((label, number if index else 0) for index, (label, number) in enumerate(levels)))\n"
        "\n"
        "        same = (node for node in reversed(self._reported.get(collector.nodeid, [])) if cut(node) == cut(collector))\n"
        "        return collector if id(collector) in self._children else next(same, collector)\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the modules of the types of their files differ (open item 28)",
        "plugin.py",
        "        return node.nodeid, type(node).__module__, type(node).__qualname__\n",
        "        return node.nodeid, type(node).__qualname__\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the classes around the types of their files differ (open item 28)",
        "plugin.py",
        "        return node.nodeid, type(node).__module__, type(node).__qualname__\n",
        "        return node.nodeid, type(node).__module__, type(node).__name__\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only what is more than one above them differs (open item 28)",
        "plugin.py",
        "        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)\n",
        "        def cut(node: pytest.Collector) -> object:\n"
        "            place = self.place(node)\n"
        "            return (place[0], *place[1:][-2:])\n"
        "\n"
        "        same = (node for node in reversed(self._reported.get(collector.nodeid, [])) if cut(node) == cut(collector))\n"
        "        return collector if id(collector) in self._children else next(same, collector)\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the collector right around them differs (open item 28)",
        "plugin.py",
        "        return collector if id(collector) in self._children else self._last.get(self.place(collector), collector)\n",
        "        def cut(node: pytest.Collector) -> object:\n"
        "            place = self.place(node)\n"
        "            return (place[0], *place[1:][:-2], *place[1:][-1:])\n"
        "\n"
        "        same = (node for node in reversed(self._reported.get(collector.nodeid, [])) if cut(node) == cut(collector))\n"
        "        return collector if id(collector) in self._children else next(same, collector)\n",
    ),
    Mutation(
        "whole-group selection: two collectors with one node id taken for one where only the types of their files differ (open item 28)",
        "plugin.py",
        "        return node.nodeid, type(node).__module__, type(node).__qualname__\n",
        "        return node.nodeid\n",
    ),
    Mutation(
        "whole-group selection: the tests of two files with one name each taken for one, so that a test left out in one is missed where that of the other is selected (open item 28)",
        "plugin.py",
        "        return node.nodeid, type(node).__module__, type(node).__qualname__\n",
        "        return type(node).__module__, type(node).__qualname__\n",
    ),
    Mutation(
        "whole-group selection: two classes of one name in one collector, which no report lists, taken for one (open item 28)",
        "plugin.py",
        "    return node.nodeid, node.name\n",
        "    return node.name\n",
    ),
    Mutation(
        "whole-group selection: a class and one that a hook makes with its node id and a name of its own taken for one (open item 28)",
        "plugin.py",
        "    return node.nodeid, node.name\n",
        "    return node.nodeid\n",
    ),
    Mutation(
        "whole-group selection: the file of a collector taken as the closest pytest.File, so that a describe block in one of two of one name is taken for the one in the other (open item 28)",
        "plugin.py",
        "        if isinstance(node, pytest.File) and isinstance(around, pytest.Session):  # of a module in no package, with --pyargs\n",
        "        if isinstance(node, pytest.File):\n",
    ),
    Mutation(
        "whole-group selection: the place of a test with no file above it its own name alone, so that the tests of a class in each of two directories are taken for one (open item 28)",
        "plugin.py",
        "        return (*self.place(around), (_label(node), number))\n",
        "        above = self.place(around) if around.getparent(pytest.File) or isinstance(node, pytest.File) else ()\n"
        "        return (*above, (_label(node), number))\n",
    ),
    Mutation(
        "whole-group selection: a file that two classes with no file above them collect taken for one (open item 28)",
        "plugin.py",
        "        if isinstance(node, pytest.File) and isinstance(around, pytest.Session):  # of a module in no package, with --pyargs\n",
        "        if isinstance(node, pytest.File) and isinstance(around, (pytest.Session, pytest.Class)):\n",
    ),
    Mutation(
        "whole-group selection: two objects of a file taken for two files where one is directly under the session (--pyargs, open item 28)",
        "plugin.py",
        "        if isinstance(node, pytest.File) and isinstance(around, pytest.Session):  # of a module in no package, with --pyargs\n",
        "        if False:\n",
    ),
    Mutation(
        "whole-group selection: two objects of what a hook gives of a module in the report of its directory taken for two where the directory has others above it (--pyargs, open item 28)",
        "plugin.py",
        "        return (*self.place(around), (_label(node), number))\n",
        "        if isinstance(around, pytest.Directory) and not isinstance(node, pytest.File):\n"
        "            return (*self.place(around.parent), around.path, (_label(node), number))\n"
        "        return (*self.place(around), (_label(node), number))\n",
    ),
    Mutation(
        "whole-group selection: two directories of one name taken for one, so that the tests of a class in the one are taken for those in the other (open item 28)",
        "plugin.py",
        "            return (node.path,)\n",
        "            return (node.path.name,)\n",
    ),
    Mutation(
        "whole-group selection: a file that two directories collect taken for one file, so that a selection of the tests of one directory passes (open item 28)",
        "plugin.py",
        "        if isinstance(node, pytest.File) and isinstance(around, pytest.Session):  # of a module in no package, with --pyargs\n",
        "        if isinstance(node, pytest.File) and isinstance(around, (pytest.Session, pytest.Directory)):\n",
    ),
    Mutation(
        "whole-group selection: two objects of a collector taken for two collectors where a hook makes the type of their file anew at each call (open item 28)",
        "plugin.py",
        "        return node.nodeid, type(node).__module__, type(node).__qualname__\n",
        "        return node.nodeid, type(node)\n",
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, only that of the selected test checked (open item 28)",
        "plugin.py",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]\n",
        "        nodes = [one for same in objects.values() for one in same if id(one) in holders]\n",
    ),
    Mutation(
        "whole-group selection: of a class in the group of the class of the selected test, the first object counts, not the last (open item 28)",
        "plugin.py",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]\n",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[:1]]\n",
    ),
    Mutation(
        "whole-group selection: the class of the selected test counts with its last object, not with that of the selected test (open item 28)",
        "plugin.py",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]\n",
        "        nodes = [same[-1] for same in objects.values()]\n",
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, that of the selected test comes first, so the error does not name the tests left out in the order of the collection (open item 28)",
        "plugin.py",
        '        return self._with_given("class", classes, nodes)\n',
        "        nodes.sort(key=lambda node: id(node) not in holders)\n"
        '        return self._with_given("class", classes, nodes)\n',
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, only those of the type of the class of the selected test count, not a unittest.TestCase beside another class (open item 28)",
        "plugin.py",
        "            if isinstance(node, pytest.Class):\n",
        "            if type(node) is type(classes[0]):\n",
    ),
    Mutation(
        "whole-group selection: a collector that is no class, with the node id of one, checked as a class (open item 28)",
        "plugin.py",
        "            if isinstance(node, pytest.Class):\n"
        "                objects.setdefault(self.place(node), []).append(node)\n",
        "            objects.setdefault(self.place(node), []).append(node)\n",
    ),
    Mutation(
        "whole-group selection: the classes that are one group told apart by their own name and number alone, so that of two in blocks of one name only one counts (open item 28)",
        "plugin.py",
        "                objects.setdefault(self.place(node), []).append(node)\n",
        "                objects.setdefault(self.place(node)[-1], []).append(node)\n",
    ),
    Mutation(
        "whole-group selection: the class of a selected test not found where a hook gives it another node id after its report (open item 28)",
        "plugin.py",
        "        for node in self._like(classes):\n",
        "        for node in self._known(classes[0].nodeid):\n",
    ),
    Mutation(
        "whole-group selection: of the objects of a class to which a hook gives another node id after their reports only the last counts (open item 28)",
        "plugin.py",
        "*(node for node in nodes if id(node) in self._children)",
        "*(node for node in nodes[-1:] if id(node) in self._children)",
    ),
    Mutation(
        "whole-group selection: the module of a selected test not found where a hook gives it another node id after its report (open item 28)",
        "plugin.py",
        "self._like(modules)",
        "self._known(modules[0].nodeid)",
    ),
    Mutation(
        "whole-group selection: the text of a collector that failed for the check taken with the escapes of a terminal (open item 28)",
        "plugin.py",
        '                lines = re.split(r"\\n(?=\\S)", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it\n',
        '                lines = re.split(r"\\n(?=\\S)", str(report.longrepr or ""))[-1].splitlines()\n',
    ),
    Mutation(
        "whole-group selection: a collector in a class that failed for the check not kept as failed (open item 28)",
        "plugin.py",
        "        if id(collector) in self._failed:\n"
        "            raise pytest.UsageError(self._failed[id(collector)])\n",
        "        if id(collector) in self._failed:\n"
        "            error = self._failed[id(collector)]\n"
        "            if isinstance(collector.parent, pytest.Class):\n"
        "                del self._failed[id(collector)]\n"
        "            raise pytest.UsageError(error)\n",
    ),
    Mutation(
        "whole-group selection: collectors collected for the check only in the first module that needs it",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        "                module = next((node for node in collector.listchain() if isinstance(node, pytest.Module)), None)\n"
        '                if self.__dict__.setdefault("_first_module", module) is not module:\n'
        "                    self._children[id(collector)] = []\n"
        "                    return []\n"
        "                report = collect_one_node(collector)\n",
    ),
    Mutation(
        "whole-group selection: a collector that failed to collect for the check taken as known when the check reaches it again",
        "plugin.py",
        "        if id(collector) in self._failed:\n"
        "            raise pytest.UsageError(self._failed[id(collector)])\n",
        "        if id(collector) in self._failed:\n"
        "            raise pytest.UsageError(self._failed.pop(id(collector)))\n",
    ),
    Mutation(
        "whole-group selection: a collector that failed to collect for the check collected again when the check reaches it again",
        "plugin.py",
        "        if id(collector) in self._failed:\n"
        "            raise pytest.UsageError(self._failed[id(collector)])\n",
        "        if id(collector) in self._failed:\n"
        "            self._reported[collector.nodeid].remove(collector)\n"
        "            del self._children[id(collector)]\n"
        "            raise pytest.UsageError(self._failed.pop(id(collector)))\n",
    ),
    Mutation(
        "whole-group selection: the copy of the collection started anew for each collection",
        "plugin.py",
        "        self._collection.add(collector, [])\n",
        "        if isinstance(collector, pytest.Session):\n"
        "            self._collection = _Collection()\n"
        "        self._collection.add(collector, [])\n",
    ),
    Mutation(
        "whole-group selection: a collector that fails to collect for the check ignored",
        "plugin.py",
        "            if report.failed:\n                lines =",
        "            if False:\n                lines =",
    ),
    Mutation(
        "whole-group selection: a collector other than a class that fails to collect for the check ignored",
        "plugin.py",
        "            if report.failed:\n                lines =",
        "            if report.failed and isinstance(collector, pytest.Class):\n                lines =",
    ),
    Mutation(
        "whole-group selection: a collector whose collection is skipped taken for one that failed",
        "plugin.py",
        "            if report.failed:\n                lines =",
        "            if not report.passed:\n                lines =",
    ),
    Mutation(
        "whole-group selection: a collector that a plugin makes in a class and whose collection is skipped taken for one that failed (open item 28)",
        "plugin.py",
        "        if report.failed:\n",
        "        if report.failed or (report.skipped and isinstance(collector.parent, pytest.Class) and not isinstance(collector, pytest.Class)):\n",
    ),
    Mutation(
        "whole-group selection: the error of a collector that fails for the check does not say what failed",
        "plugin.py",
        "(f\": {' '.join(line.strip() for line in lines)}\" if lines else \"\")",
        '""',
    ),
    Mutation(
        "whole-group selection: a collector that fails to collect for the check without a text ignored (open item 28)",
        "plugin.py",
        "            if report.failed:\n                lines =",
        "            if report.failed and str(report.longrepr).strip():\n                lines =",
    ),
    Mutation(
        "whole-group selection: the error of a collector whose failed report has no text ends with 'None' (open item 28)",
        "plugin.py",
        '                lines = re.split(r"\\n(?=\\S)", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it\n',
        '                lines = re.split(r"\\n(?=\\S)", str(report.longrepr).strip())[-1].splitlines()\n',
    ),
    Mutation(
        "whole-group selection: the error of a collector that fails for the check has the beginning of its text, not the last line (open item 28)",
        "plugin.py",
        '                lines = re.split(r"\\n(?=\\S)", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it\n',
        '                lines = re.split(r"\\n(?=\\S)", report.longreprtext)[0].splitlines()\n',
    ),
    Mutation(
        "whole-group selection: the error of a collector that fails for the check has the last line of its text alone, also where that is a value (open item 28)",
        "plugin.py",
        '                lines = re.split(r"\\n(?=\\S)", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it\n',
        "                lines = report.longreprtext.splitlines()[-1:]\n",
    ),
    Mutation(
        "whole-group selection: the error of a collector that fails for the check has a line that a tab indents alone, without the one above it (open item 28)",
        "plugin.py",
        '                lines = re.split(r"\\n(?=\\S)", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it\n',
        '                lines = re.split(r"\\n(?=[^ ])", report.longreprtext)[-1].splitlines()  # the last line, and what is indented below it\n',
    ),
    Mutation(
        "whole-group selection: the error of a collector in a class that fails for the check does not say what failed (open item 28)",
        "plugin.py",
        "(f\": {' '.join(line.strip() for line in lines)}\" if lines else \"\")",
        "(f\": {' '.join(line.strip() for line in lines)}\" if lines and not isinstance(collector.parent, pytest.Class) else \"\")",
    ),
    Mutation(
        "whole-group selection: the tests of a collector collected for the check run and counted",
        "plugin.py",
        "                report = collect_one_node(collector)\n",
        # They join the run once the check has passed: before it, a test that is not classified ends in a crash.
        "                report = collect_one_node(collector)\n"
        "                tests = [child for child in report.result if isinstance(child, pytest.Item)]\n"
        "                late = pytest.hookimpl(tryfirst=True)(lambda self, session: session.items.extend(tests))\n"
        '                collector.config.pluginmanager.register(type("Late", (), {"pytest_runtestloop": late})())\n',
    ),
    # plugin.py: the plan
    Mutation(
        "plan printed despite collection errors",
        "plugin.py",
        '    if session.testsfailed and (in_worker or not config.getoption("continue_on_collection_errors")):\n',
        "    if session.testsfailed and in_worker:\n",
    ),
    Mutation(
        "notice in place of the plan given despite collection errors when turned off or left alone",
        "plugin.py",
        '    if session.testsfailed and (in_worker or not config.getoption("continue_on_collection_errors")):\n',
        '    if run is not None and run.classification is not None and session.testsfailed and (in_worker or not config.getoption("continue_on_collection_errors")):\n',
    ),
    Mutation(
        "tests run after a collection error with --waves-plan and --continue-on-collection-errors when turned off or left alone",
        "plugin.py",
        '    if session.testsfailed and (in_worker or not config.getoption("continue_on_collection_errors")):\n',
        "    classified = run is not None and run.classification is not None\n"
        '    if session.testsfailed and (in_worker or not (classified and config.getoption("continue_on_collection_errors"))):\n',
    ),
    Mutation(
        "tests run after the plan",
        "plugin.py",
        "        write(line)\n    return True",
        "        write(line)\n    return None",
    ),
    Mutation(
        "plan and stop for collection errors made after other run loop hooks (runtestloop without tryfirst)",
        "plugin.py",
        "@pytest.hookimpl(tryfirst=True)\ndef pytest_runtestloop",
        "def pytest_runtestloop",
    ),
    Mutation(
        "no notice in place of the plan when turned off",
        "plugin.py",
        '        lines = ["no plan: pytest-waves is turned off (--no-waves)"]',
        "        lines = []",
    ),
    Mutation(
        "no notice in place of the plan when the run is left alone",
        "plugin.py",
        '        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]',
        "        lines = []",
    ),
    Mutation(
        "notice of a run left alone given when turned off",
        "plugin.py",
        '    if run is None:\n        lines = ["no plan: pytest-waves is turned off (--no-waves)"]',
        '    if run is None:\n        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]',
    ),
    Mutation(
        "notice of turned off given when the run is left alone",
        "plugin.py",
        "    elif run.classification is None:\n"
        '        lines = ["no plan: this run uses none of the pytest-waves settings and markers"]',
        "    elif run.classification is None:\n"
        '        lines = ["no plan: pytest-waves is turned off (--no-waves)"]',
    ),
    Mutation(
        "empty line before the plan with -q as well",
        "plugin.py",
        "    if reporter is not None and config.get_verbosity() >= 0:\n",
        "    if reporter is not None:\n",
    ),
    Mutation(
        "plan and its notices not printed with -q",
        "plugin.py",
        "    for line in lines:\n        write(line)\n",
        "    for line in lines:\n"
        "        if reporter is None or config.get_verbosity() >= 0:\n"
        "            write(line)\n",
    ),
    Mutation(
        "plan with -q leaves out the tests of the groups",
        "plugin.py",
        "    for line in lines:\n        write(line)\n",
        "    for line in lines:\n"
        '        if config.get_verbosity() >= 0 or not line.startswith("    "):\n'
        "            write(line)\n",
    ),
    Mutation(
        "plan takes groups of the same key for one group",
        "plugin.py",
        "                tests.setdefault(group, []).append(item.nodeid)",
        "                tests.setdefault(next((other for other in tests if other.key == group.key), group), []).append(item.nodeid)",
    ),
    Mutation(
        "plan does not say which groups stop",
        "plugin.py",
        '("stop on failure", stops), ',
        "",
    ),
    Mutation(
        "plan does not say that a file group stops (open item 23)",
        "plugin.py",
        '("stop on failure", stops), ',
        '("stop on failure", {group for group in stops if group.kind != "file"}), ',
    ),
    Mutation(
        "plan does not say which groups allow no partial selection (open item 21)",
        "plugin.py",
        ', ("no partial selection", wholes)]',
        "]",
    ),
    Mutation(
        "plan does not say that a class group allows no partial selection",
        "plugin.py",
        '("no partial selection", wholes)]',
        '("no partial selection", {group for group in wholes if group.kind == "module"})]',
    ),
    Mutation(
        "plan shows one of the two keywords of a group that has both (open item 21)",
        "plugin.py",
        """            yield f"{line} ({', '.join(flags)})" if flags else line\n""",
        """            yield f"{line} ({flags[-1]})" if flags else line\n""",
    ),
    Mutation(
        "plan calls every group a group, so a named or a file group reads as the module group (open item 23)",
        "plugin.py",
        '            line = f"  {title(group)} {group.key}"',
        '            line = f"  group {group.key}"',
    ),
    # plugin.py and scheduler.py: collection errors (open item 18)
    Mutation(
        "collection errors: a sequential run goes on with --continue-on-collection-errors",
        "plugin.py",
        '    if run is not None and run.sequential and config.getoption("continue_on_collection_errors") and not runs_no_test:\n'
        "        _stop_after_collection_errors(session)\n",
        "",
    ),
    Mutation(
        "collection errors: pytest-waves stops a sequential run that pytest stops itself",
        "plugin.py",
        '    if run is not None and run.sequential and config.getoption("continue_on_collection_errors") and not runs_no_test:\n'
        "        _stop_after_collection_errors(session)\n",
        "    if run is not None and run.sequential and not runs_no_test:\n"
        "        _stop_after_collection_errors(session)\n",
    ),
    Mutation(
        "collection errors stop --collect-only",
        "plugin.py",
        'config.getoption("waves_plan") or config.getoption("collectonly")',
        'config.getoption("waves_plan")',
    ),
    Mutation(
        "collection errors stop a sequential run that pytest-waves leaves alone",
        "plugin.py",
        '    if run is not None and run.sequential and config.getoption("continue_on_collection_errors") and not runs_no_test:\n'
        "        _stop_after_collection_errors(session)\n",
        '    if run is not None and run.worker is None and config.getoption("continue_on_collection_errors") and not runs_no_test:\n'
        "        _stop_after_collection_errors(session)\n",
    ),
    Mutation(
        "collection errors stop the plan",
        "plugin.py",
        'config.getoption("waves_plan") or config.getoption("collectonly")',
        'config.getoption("collectonly")',
    ),
    Mutation(
        "collection errors stop a sequential run at the end of collection, before the other plugins see it "
        "(the stop in collection_finish)",
        "plugin.py",
        "            _put_in_order(session.items, self.classification)\n",
        "            _put_in_order(session.items, self.classification)\n"
        "            config = session.config\n"
        "            if (\n"
        "                self.worker is None\n"
        '                and config.getoption("continue_on_collection_errors")\n'
        '                and not config.getoption("collectonly")\n'
        '                and not config.getoption("waves_plan")\n'
        "            ):\n"
        "                _stop_after_collection_errors(session)\n",
    ),
    Mutation(
        "collection errors: the workers stop themselves as well (run.sequential replaced by a classification)",
        "plugin.py",
        '    if run is not None and run.sequential and config.getoption("continue_on_collection_errors") and not runs_no_test:\n'
        "        _stop_after_collection_errors(session)\n",
        '    if run is not None and run.classification is not None and config.getoption("continue_on_collection_errors") and not runs_no_test:\n'
        "        _stop_after_collection_errors(session)\n",
    ),
    Mutation(
        "collection errors: a parallel run goes on (the stop taken out of schedule)",
        "scheduler.py",
        "        self._stop_after_collection_errors()\n        self._plan()\n",
        "        self._plan()\n",
    ),
    Mutation(
        "collection errors stop a parallel run only after the scheduler has sent the first tests "
        "(the stop in schedule after _send)",
        "scheduler.py",
        "        self._stop_after_collection_errors()\n        self._plan()\n        self._give_verdict()\n"
        "        self._pass_finished_waves()\n        self._send()\n",
        "        self._plan()\n        self._give_verdict()\n        self._pass_finished_waves()\n        self._send()\n"
        "        self._stop_after_collection_errors()\n",
    ),
    Mutation(
        "collection errors stop a parallel run before the last test list is compared (the stop in the hook "
        "at the last worker's event)",
        "plugin.py",
        "        if self._scheduler is not None:\n            self._scheduler.classification = classification\n",
        "        if self._scheduler is not None:\n            self._scheduler.classification = classification\n"
        "            if len(self._scheduler._collections) == self._workers - 1:\n"
        "                _stop_after_collection_errors(self._session)\n",
    ),
    Mutation(
        "collection errors stop a parallel run at the first worker that reports one (the stop in the hook)",
        "plugin.py",
        "        if self._scheduler is not None:\n            self._scheduler.classification = classification\n",
        "        if self._scheduler is not None:\n            self._scheduler.classification = classification\n"
        "            _stop_after_collection_errors(self._session)\n",
    ),
    Mutation(
        "collection errors stop a parallel run only with --continue-on-collection-errors",
        "plugin.py",
        "partial(_stop_after_collection_errors, self._session)",
        "(partial(_stop_after_collection_errors, self._session) "
        'if config.getoption("continue_on_collection_errors") else (lambda: None))',
    ),
    Mutation(
        "collection errors: the run stops when collection has none (the condition on session.testsfailed dropped)",
        "plugin.py",
        "    if not errors:\n        return\n",
        "",
    ),
    Mutation(
        "collection errors: a run that collected no test is not stopped",
        "plugin.py",
        "    if not errors:\n",
        "    if not errors or not session.testscollected:\n",
    ),
    Mutation(
        "collection errors: no line says why the run stops",
        "plugin.py",
        '        reporter.write_line("pytest-waves runs no test: a test that failed to collect has no known wave")\n',
        "        pass\n",
    ),
    Mutation(
        "collection errors: with -q, no line says why pytest-waves stops the run",
        "plugin.py",
        '    if reporter is not None:\n        reporter.write_line("pytest-waves runs no test',
        "    if reporter is not None and session.config.get_verbosity() >= 0:\n"
        '        reporter.write_line("pytest-waves runs no test',
    ),
    Mutation(
        "collection errors: the line is written without asking whether the terminal plugin is there",
        "plugin.py",
        '    if reporter is not None:\n        reporter.write_line("pytest-waves runs no test',
        '    if True:\n        reporter.write_line("pytest-waves runs no test',
    ),
    Mutation(
        "collection errors counted in the plural only",
        "plugin.py",
        "{errors} error{'s' if errors != 1 else ''} during collection",
        "{errors} errors during collection",
    ),
    Mutation(
        "collection errors: the number of errors is not given",
        "plugin.py",
        "    errors = session.testsfailed\n",
        "    errors = 1 if session.testsfailed else 0\n",
    ),
    Mutation(
        "collection errors end the run as a usage error (exit code 4)",
        "plugin.py",
        '    raise session.Interrupted(f"{errors}',
        '    raise pytest.UsageError(f"{errors}',
    ),
    # plugin.py: the parallel run
    Mutation(
        "distribution left on for the plan",
        "plugin.py",
        '        config.option.dist = "no"\n',
        "        pass\n",
    ),
    Mutation(
        "distribution left on for the plan when turned off",
        "plugin.py",
        '    if config.getoption("waves_plan") and config.getoption("dist", "no") != "no":',
        '    if config.getoption("waves_plan") and not config.getoption("no_waves")'
        ' and config.getoption("dist", "no") != "no":',
    ),
    Mutation(
        "distribution turned off for the plan only for --dist load",
        "plugin.py",
        'config.getoption("dist", "no") != "no"',
        'config.getoption("dist", "no") == "load"',
    ),
    Mutation(
        "distribution turned off for the plan only when -n is given",
        "plugin.py",
        'config.getoption("dist", "no") != "no"',
        'config.getoption("numprocesses", None)',
    ),
    Mutation(
        "option of pytest-xdist looked at for the plan without asking whether it is there",
        "plugin.py",
        'config.getoption("dist", "no")',
        'config.getoption("dist")',
    ),
    Mutation(
        "worker ends with the configuration error itself",
        "plugin.py",
        "            if self.worker is None:\n                raise\n",
        "            if True:\n                raise\n",
    ),
    Mutation(
        "worker keeps the configuration error to itself",
        "plugin.py",
        "            self._channel.write_configuration_error(self.worker, str(error))\n",
        "            pass\n",
    ),
    Mutation(
        "worker writes the configuration error into the channel and ends with it as well",
        "plugin.py",
        "            self._channel.write_configuration_error(self.worker, str(error))\n            return\n",
        "            self._channel.write_configuration_error(self.worker, str(error))\n            raise\n",
    ),
    Mutation(
        "worker does not put its classification into the channel",
        "plugin.py",
        "                self._channel.write_classification(self.worker, self.classification)\n",
        "                pass\n",
    ),
    Mutation(
        "worker of a run that is left alone writes into the channel",
        "plugin.py",
        "        if classification is not None:\n"
        "            self.classification = classification.with_earlier(self.classification)\n",
        "        if classification is None and self.worker is not None:\n"
        "            self._channel.write_classification(self.worker, Classification((), frozenset(), {}, frozenset()))\n"
        "        if classification is not None:\n"
        "            self.classification = classification.with_earlier(self.classification)\n",
    ),
    Mutation(
        "controller reads what the first worker found, for every worker",
        "plugin.py",
        "        classification = self._channel.read_classification(node.workerinput[_WORKER])\n",
        "        classification = self._channel.read_classification(0)\n",
    ),
    Mutation(
        "file of a worker named by the id of the worker",
        "plugin.py",
        "        node.workerinput[_WORKER] = self._workers\n",
        '        node.workerinput[_WORKER] = node.workerinput["workerid"]\n',
    ),
    Mutation(
        "channel made in every run, not when the first worker is about to start",
        "plugin.py",
        "        self._channel: Channel | None = None\n        self._workers = 0\n",
        "        self._channel: Channel | None = Channel.create()\n"
        "        config.add_cleanup(self._channel.remove)\n"
        "        self._workers = 0\n",
    ),
    Mutation(
        "channel left behind after the run",
        "plugin.py",
        "            self._config.add_cleanup(self._channel.remove)\n",
        "            pass\n",
    ),
    Mutation(
        "channel removed when the session ends, before pytest-xdist has ended the workers",
        "plugin.py",
        "            self._config.add_cleanup(self._channel.remove)\n",
        "            remove = self._channel.remove\n"
        "            hook = pytest.hookimpl(tryfirst=True)(lambda self: remove())\n"
        '            self._config.pluginmanager.register(type("AtEnd", (), {"pytest_sessionfinish": hook})())\n',
    ),
    Mutation(
        "channel removed when the session ends, which a session that failed to start never does",
        "plugin.py",
        "            self._config.add_cleanup(self._channel.remove)\n",
        "            remove = self._channel.remove\n"
        "            hook = pytest.hookimpl(trylast=True)(lambda self: remove())\n"
        '            self._config.pluginmanager.register(type("AtEnd", (), {"pytest_sessionfinish": hook})())\n',
    ),
    Mutation(
        "every worker gets a channel of its own",
        "plugin.py",
        "        if self._channel is None:\n            self._channel = Channel.create()",
        "        if True:\n            self._channel = Channel.create()",
    ),
    Mutation(
        "hook of pytest-xdist not optional (pytest_configure_node)",
        "plugin.py",
        "    @pytest.hookimpl(optionalhook=True)\n    def pytest_configure_node",
        "    @pytest.hookimpl\n    def pytest_configure_node",
    ),
    Mutation(
        "hook of pytest-xdist not optional (pytest_xdist_node_collection_finished)",
        "plugin.py",
        "    @pytest.hookimpl(optionalhook=True)\n    def pytest_xdist_node_collection_finished",
        "    @pytest.hookimpl\n    def pytest_xdist_node_collection_finished",
    ),
    Mutation(
        "hook of pytest-xdist not optional (pytest_xdist_make_scheduler)",
        "plugin.py",
        "    @pytest.hookimpl(optionalhook=True)\n    def pytest_xdist_make_scheduler",
        "    @pytest.hookimpl\n    def pytest_xdist_make_scheduler",
    ),
    # plugin.py: the scheduler
    Mutation(
        "scheduler not installed",
        "plugin.py",
        "        self._scheduler = WaveScheduling(\n"
        "            config, self._workers, self._channel, partial(_stop_after_collection_errors, self._session)\n"
        "        )\n        return self._scheduler\n",
        "        return None\n",
    ),
    Mutation(
        "scheduler installed in a run without a declaration of waves",
        "plugin.py",
        '        if not config.getini("waves"):\n            return None\n        self._scheduler',
        "        self._scheduler",
    ),
    Mutation(
        "scheduler installed only for --dist load",
        "plugin.py",
        '        if not config.getini("waves"):\n',
        '        if not config.getini("waves") or config.getoption("dist") != "load":\n',
    ),
    Mutation(
        "distribution left to pytest-xdist in the modes of --dist other than load and each",
        "plugin.py",
        '        if not config.getini("waves"):\n',
        '        if not config.getini("waves") or config.getoption("dist") not in ("load", "each"):\n',
    ),
    Mutation(
        "scheduler expects one worker less than there are",
        "plugin.py",
        "            config, self._workers, self._channel, ",
        "            config, self._workers - 1, self._channel, ",
    ),
    Mutation(
        "scheduler does not get the classification",
        "plugin.py",
        "            self._scheduler.classification = classification\n",
        "            pass\n",
    ),
    Mutation(
        "controller does not give the reports to the scheduler",
        "plugin.py",
        "            self._scheduler.add_report(report)\n",
        "            pass\n",
    ),
    # plugin.py: stops and crashes
    Mutation(
        "controller does not tell the scheduler which tests have started",
        "plugin.py",
        "            self._scheduler.add_start(nodeid)\n",
        "            pass\n",
    ),
    Mutation(
        "worker restart limit not set",
        "plugin.py",
        '                config.option.maxworkerrestart = "0"\n',
        "                pass\n",
    ),
    Mutation(
        "worker restart limit set in a run without a declaration of waves",
        "plugin.py",
        '            if config.getini("waves"):\n',
        "            if True:\n",
    ),
    Mutation(
        "worker restart limit that the user gives with --max-worker-restart kept in a run with declared waves",
        "plugin.py",
        '            if config.getini("waves"):\n',
        '            if config.getini("waves") and config.getoption("maxworkerrestart", None) is None:\n',
    ),
    Mutation(
        "worker restart limit set only when -n starts the workers",
        "plugin.py",
        '            if config.getini("waves"):\n',
        '            if config.getini("waves") and config.getoption("numprocesses", None):\n',
    ),
    Mutation(
        "worker restart limit set only for --dist load",
        "plugin.py",
        '            if config.getini("waves"):\n',
        '            if config.getini("waves") and config.getoption("dist", "no") == "load":\n',
    ),
    Mutation(
        "worker restart limit set also when turned off (--no-waves)",
        "plugin.py",
        "    # When turned off, pytest-waves registers its markers and settings and does nothing else.\n",
        '    if config.getini("waves"):\n'
        '        config.option.maxworkerrestart = "0"\n'
        "    # When turned off, pytest-waves registers its markers and settings and does nothing else.\n",
    ),
    Mutation(
        "worker restart limit set when turned off where the user gives --max-worker-restart",
        "plugin.py",
        '    if not config.getoption("no_waves"):\n        config.stash[_run_key]',
        '    if config.getoption("no_waves") and getattr(config.option, "maxworkerrestart", None) is not None:\n'
        '        config.option.maxworkerrestart = "0"\n'
        '    if not config.getoption("no_waves"):\n'
        "        config.stash[_run_key]",
    ),
    Mutation(
        "no error for a worker that went down without a crash item",
        "plugin.py",
        '        self._config.hook.pytest_collectreport(report=pytest.CollectReport(worker, "failed", message, []))\n',
        "        pass\n",
    ),
    Mutation(
        "no error for a worker that goes down before the tests are handed out or after the last test has finished",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or self._scheduler is None\n"
        "            or not self._scheduler.has_pending\n"
        "            or self._scheduler.crash_item(node) is not None\n"
        "        ):\n",
    ),
    Mutation(
        "no error for a worker that goes down before every worker has sent its test list",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or self._scheduler is None\n"
        "            or not self._scheduler.collection_is_completed\n"
        "            or self._scheduler.crash_item(node) is not None\n"
        "        ):\n",
    ),
    Mutation(
        "no error for a worker that goes down between its own test list and that of the last worker",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or self._scheduler is None\n"
        "            or (node in self._scheduler._collections and not self._scheduler.collection_is_completed)\n"
        "            or self._scheduler.crash_item(node) is not None\n"
        "        ):\n",
    ),
    Mutation(
        "no error for a worker that goes down before it has told the controller that it started (a worker the scheduler does not know)",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or self._scheduler is None\n"
        "            or node not in self._scheduler.nodes\n"
        "            or self._scheduler.crash_item(node) is not None\n"
        "        ):\n",
    ),
    Mutation(
        "no error for a worker that goes down while it collects (the crash item asked for only once there is a classification)",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or self._scheduler is None\n"
        "            or self._scheduler.classification is None\n"
        "            or self._scheduler.crash_item(node) is not None\n"
        "        ):\n",
    ),
    Mutation(
        "no error for a worker that goes down after every test has finished",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or self._scheduler is None\n"
        "            or self._scheduler.tests_finished\n"
        "            or self._scheduler.crash_item(node) is not None\n"
        "        ):\n",
    ),
    Mutation(
        "error reported for a worker that exits normally",
        "plugin.py",
        "        if error is None or self._scheduler is None or ",
        "        if self._scheduler is None or ",
    ),
    Mutation(
        "error reported for a worker that has a crash item",
        "plugin.py",
        " or self._scheduler.crash_item(node) is not None:\n            return\n",
        ":\n            return\n",
    ),
    Mutation(
        "worker that went down in a run that pytest-waves does not distribute handled as in one it does",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if error is None or (self._scheduler is not None and self._scheduler.crash_item(node) is not None):\n",
    ),
    Mutation(
        "error in a run that pytest-waves leaves alone for a worker that goes down before any test list has arrived",
        "plugin.py",
        "        if error is None or self._scheduler is None or self._scheduler.crash_item(node) is not None:\n",
        "        if (\n"
        "            error is None\n"
        "            or (self._scheduler is None and self._session.testscollected)\n"
        "            or (self._scheduler is not None and self._scheduler.crash_item(node) is not None)\n"
        "        ):\n",
    ),
    Mutation(
        "test that was left out looked for in the output of a worker that has crashed, which has none",
        "plugin.py",
        "        if error is None and _LEFT_OUT in node.workeroutput:\n",
        "        if _LEFT_OUT in node.workeroutput:\n",
    ),
    Mutation(
        "error for a worker that has left out a test also where a worker has crashed",
        "plugin.py",
        "        if not self._crashed or not self._session.testsfailed:\n",
        "        if True:\n",
    ),
    Mutation(
        "no error for a worker that has left out a test where another one has crashed and nothing has reported that",
        "plugin.py",
        "        if not self._crashed or not self._session.testsfailed:\n",
        "        if not self._crashed:\n",
    ),
    Mutation(
        "no error for a worker that has left out a test where another test has failed",
        "plugin.py",
        "        if not self._crashed or not self._session.testsfailed:\n",
        "        if not self._session.testsfailed:\n",
    ),
    Mutation(
        "crash of a worker forgotten when another one ends",
        "plugin.py",
        "        self._crashed = self._crashed or error is not None\n",
        "        self._crashed = error is not None\n",
    ),
    Mutation(
        "error for a worker that has left out a test also where pytest-xdist has stopped the run",
        "plugin.py",
        "        result = yield\n        if not self._crashed or not self._session.testsfailed:\n",
        "        try:\n            return (yield)\n        finally:\n          if not self._crashed or not self._session.testsfailed:\n",
    ),
    Mutation(
        "error for a worker that has left out a test after the wrappers of other plugins (runtestloop without trylast)",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n    def pytest_runtestloop(self)",
        "    @pytest.hookimpl(wrapper=True)\n    def pytest_runtestloop(self)",
    ),
    Mutation(
        "result of the run loop kept from the wrappers of other plugins",
        "plugin.py",
        "                self._config.hook.pytest_collectreport(report=report)\n        return result\n",
        "                self._config.hook.pytest_collectreport(report=report)\n",
    ),
    Mutation(
        "hook of pytest-xdist not optional (pytest_testnodedown)",
        "plugin.py",
        "    @pytest.hookimpl(optionalhook=True)\n    def pytest_testnodedown",
        "    @pytest.hookimpl\n    def pytest_testnodedown",
    ),
    Mutation(
        "error for a worker that went down does not say that no test was running on it",
        "plugin.py",
        'f"worker {worker} went down with no test running on it: {error}"',
        'f"worker {worker} went down: {error}"',
    ),
    # scheduler.py: the test lists
    Mutation(
        "test lists of the workers not compared",
        "scheduler.py",
        "            if tests != first_tests:\n",
        "            if False:\n",
    ),
    Mutation(
        "test lists of the workers compared without their order",
        "scheduler.py",
        "            if tests != first_tests:\n",
        "            if sorted(tests) != sorted(first_tests):\n",
    ),
    Mutation(
        "only the second worker's test list compared with the first, not those of the workers after it",
        "scheduler.py",
        "        if self._collections:\n            first, first_tests",
        "        if len(self._collections) == 1:\n            first, first_tests",
    ),
    Mutation(
        "only the last worker's test list compared with the first, not those of the workers before it",
        "scheduler.py",
        "        if self._collections:\n            first, first_tests",
        "        if self._collections and len(self._collections) == self._workers - 1:\n"
        "            first, first_tests",
    ),
    Mutation(
        "tests handed out before every worker has sent its test list",
        "scheduler.py",
        "        return len(self._collections) >= self._workers\n",
        "        return len(self._collections) >= 1\n",
    ),
    # scheduler.py: what pytest-xdist reads
    Mutation(
        "tests_finished as the built-in schedulers have it: every worker has fewer than two items",
        "scheduler.py",
        "        return self._unfinished is not None and not any(self._unfinished)\n",
        "        return self._unfinished is not None and not any(self._unassigned) and not any(self._rest.values())"
        " and all(len(sent) < 2 for sent in self._sent.values())\n",
    ),
    Mutation(
        "has_pending true before the tests are handed out",
        "scheduler.py",
        "        return self._unfinished is not None and any(self._unfinished)\n",
        "        return True\n",
    ),
    # scheduler.py: groups and items
    Mutation(
        "groups taken by wave only, not by group",
        "scheduler.py",
        "            groups.setdefault(self.classification.groups[nodeid], []).append(index)\n",
        '            groups.setdefault(self.classification.groups[nodeid]._replace(kind="", key=""), []).append(index)\n',
    ),
    Mutation(
        "scheduler takes groups of one wave and key as one unit, whatever their kind (open item 23)",
        "scheduler.py",
        "            groups.setdefault(self.classification.groups[nodeid], []).append(index)\n",
        '            groups.setdefault(self.classification.groups[nodeid]._replace(kind=""), []).append(index)\n',
    ),
    Mutation(
        "groups of a wave taken from the last",
        "scheduler.py",
        "                return groups.pop(0)\n",
        "                return groups.pop()\n",
    ),
    Mutation(
        "tests of a group sent from the last",
        "scheduler.py",
        "        item = rest[0]\n",
        "        item = rest[-1]\n",
    ),
    Mutation(
        "failed send to a worker that has gone down not caught",
        "scheduler.py",
        "        try:\n"
        "            node.send_runtest_some([item])\n"
        "        except OSError:\n"
        "            return  # the worker has gone down\n",
        "        node.send_runtest_some([item])\n",
    ),
    Mutation(
        "each worker gets its next item before the next worker gets a test",
        "scheduler.py",
        "        for _ in range(2):\n            for node in self.nodes:\n                self._send_one(node)\n",
        "        for node in self.nodes:\n            self._send_one(node)\n            self._send_one(node)\n",
    ),
    Mutation(
        "a worker gets three items in advance, not two",
        "scheduler.py",
        "len(sent) == 2",
        "len(sent) == 3",
    ),
    Mutation(
        "items sent to a worker that has received the shutdown command",
        "scheduler.py",
        "        if node.shutting_down or len(sent) == 2:\n",
        "        if len(sent) == 2:\n",
    ),
    Mutation(
        "workers without a group kept until the run ends",
        "scheduler.py",
        "        if not rest:\n            node.shutdown()\n            return\n",
        "        if not rest:\n            if sent:\n                node.shutdown()\n            return\n",
    ),
    # scheduler.py: the barrier and parking
    Mutation(
        "parked worker gets its next item before its wave has its verdict",
        "scheduler.py",
        "        if sent and self._wave[sent[0]] > self._current:\n"
        "            return  # parked: nothing is sent until the wave of its test has its verdict\n",
        "",
    ),
    Mutation(
        "next wave starts while the last test of the current wave is still running",
        "scheduler.py",
        "not self._unfinished[self._current]",
        "self._unfinished[self._current] <= (not self._unassigned[self._current])",
    ),
    Mutation(
        "wave without tests does not pass by itself",
        "scheduler.py",
        "        while self._current < len(self._unfinished)",
        "        if self._current < len(self._unfinished)",
    ),
    Mutation(
        "first wave without tests not passed when the tests are handed out, so that no wave after it starts",
        "scheduler.py",
        "        self._give_verdict()\n"
        "        self._pass_finished_waves()\n",
        "        self._give_verdict()\n",
    ),
    Mutation(
        "waves without tests passed before the first one has its verdict, so that a parallel run in which no test is selected ends with an internal error",
        "scheduler.py",
        "        self._give_verdict()\n"
        "        self._pass_finished_waves()\n",
        "        self._pass_finished_waves()\n"
        "        self._give_verdict()\n",
    ),
    Mutation(
        "worker parks on the most distant wave, not the nearest",
        "scheduler.py",
        "        for groups in self._unassigned[self._current :]:\n",
        "        for groups in self._unassigned[self._current : self._current + 1] + self._unassigned[: self._current : -1]:\n",
    ),
    Mutation(
        "worker parks only on the next wave, not the nearest that has a group left",
        "scheduler.py",
        "        for groups in self._unassigned[self._current :]:\n",
        "        for groups in self._unassigned[self._current : self._current + 2]:\n",
    ),
    # scheduler.py: the verdicts
    Mutation(
        "no verdict for the first wave",
        "scheduler.py",
        "        self._plan()\n        self._give_verdict()\n",
        "        self._plan()\n",
    ),
    Mutation(
        "verdict for the first wave given only after the first tests are sent",
        "scheduler.py",
        "        self._give_verdict()\n"
        "        self._pass_finished_waves()\n"
        "        self._send()\n"
        "\n"
        "    def add_report",
        "        self._pass_finished_waves()\n"
        "        self._send()\n"
        "        if self._current < len(self._unfinished):\n"
        "            self._give_verdict()\n"
        "\n"
        "    def add_report",
    ),
    Mutation(
        "no verdict for the waves after the first",
        "scheduler.py",
        "            if self._current < len(self._unfinished):\n                self._give_verdict()\n",
        "",
    ),
    Mutation(
        "verdict to run every wave, whatever the waves before it did",
        "scheduler.py",
        "self._state.blocked_by(wave))",
        "None)",
    ),
    Mutation(
        "verdict for the wave before given to the current wave",
        "scheduler.py",
        "        wave = self.classification.waves[self._current]\n",
        "        wave = self.classification.waves[max(self._current - 1, 0)]\n",
    ),
    Mutation(
        "report counted for the first wave, not for the wave of its test",
        "scheduler.py",
        "        self._failures.add(self.classification.groups[test], test, report)\n",
        "        group = self.classification.groups[test]\n"
        "        self._failures.add(group._replace(wave=self.classification.waves[0]), test, report)\n",
    ),
    Mutation(
        "scheduler does not count the reports of a stopping group for its wave",
        "scheduler.py",
        "        self._failures.add(self.classification.groups[test], test, report)\n",
        "        class Apart(Group):\n"
        "            wave = None  # equal to the group, which stops, but its failures count for no wave\n"
        "\n"
        "        group = self.classification.groups[test]\n"
        "        self._failures.add(Apart(*group) if group in self.classification.stops else group, test, report)\n",
    ),
    Mutation(
        "crash item withheld in a group that does not stop, once a test of it has failed",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):",
        "        if self._failures.first(group) not in (None, test):",
    ),
    Mutation(
        "scheduler takes any report of a stopping group for its failure",
        "scheduler.py",
        "        self._failures.add(self.classification.groups[test], test, report)\n",
        "        self._failures.add(self.classification.groups[test], test, report)\n"
        "        if self.classification.groups[test] in self.classification.stops:\n"
        "            self._failures._failed.setdefault(self.classification.groups[test], {}).setdefault(0, test)\n",
    ),
    Mutation(
        "scheduler notes the stop of a group only after a failure of the call, not of setup or teardown",
        "scheduler.py",
        "        self._failures.add(self.classification.groups[test], test, report)\n",
        "        self._failures.add(self.classification.groups[test], test, report)\n"
        '        if report.failed and report.when != "call":\n'
        "            self._failures._failed[self.classification.groups[test]].popitem()\n",
    ),
    Mutation(
        "scheduler counts a failure for every group of the same wave and key, such as a named group that has the key of the module's (open item 23)",
        "scheduler.py",
        "        self._failures.add(self.classification.groups[test], test, report)\n",
        "        group = self.classification.groups[test]\n"
        "        for other in set(self.classification.groups.values()):\n"
        "            if (other.wave, other.key) == (group.wave, group.key):\n"
        "                self._failures.add(other, test, report)\n",
    ),
    Mutation(
        "scheduler notes the last failure of a stopping group, not the first",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):",
        "        if group in self.classification.stops and (\n"
        "            next(reversed(self._failures._failed.get(group, {}).values()), None) not in (None, test)\n"
        "        ):",
    ),
    Mutation(
        "scheduler does not note the start of an attempt, so a rerun takes back the failures of an earlier attempt that counts (open item 28)",
        "scheduler.py",
        "        self._failures.start(nodeid)\n",
        "",
    ),
    Mutation(
        "changes after the collection: a test in the list of a worker whose wave is not known ends the run with an internal error (open item 28)",
        "scheduler.py",
        "            if nodeid not in self.classification.groups:\n"
        "                raise unknown(nodeid)  # a hook changed the tests before the worker sent its list\n",
        "",
    ),
    Mutation(
        "node ids that change: a test known by its first report not taken for started, so that a crash in it gives no crash item (open item 28)",
        "scheduler.py",
        "        if sent:\n"
        "            test = self._collections[report.node][sent[0]]\n"
        "            self._started.add(test)\n",
        "        if sent:\n"
        "            test = self._collections[report.node][sent[0]]\n",
    ),
    Mutation(
        "node ids that change: a report of a worker with the node id of another test counts for that one (open item 28)",
        "scheduler.py",
        "        if sent:\n"
        "            test =",
        "        if sent and test not in self.classification.groups:\n"
        "            test =",
    ),
    Mutation(
        "node ids that change: a report of a worker counts for the last test that it was sent (open item 28)",
        "scheduler.py",
        "[sent[0]]\n"
        "            self._started",
        "[sent[-1]]\n"
        "            self._started",
    ),
    Mutation(
        "report that a worker sends once its last test has ended ends the run with an internal error (open item 28)",
        "scheduler.py",
        "        if sent:\n"
        "            test = self._collections[report.node][sent[0]]\n",
        "        if sent is not None:\n"
        "            test = self._collections[report.node][sent[0]]\n",
    ),
    Mutation(
        "node ids that change: a report that a plugin makes in the controller for something that is no test ends the run with an internal error (open item 28)",
        "scheduler.py",
        "        elif self.classification is None or test not in self.classification.groups:\n",
        "        elif self.classification is None:\n",
    ),
    Mutation(
        "node ids that change: a report that a plugin makes in the controller before the tests are there ends the run with an internal error (open item 28)",
        "scheduler.py",
        "        elif self.classification is None or test not in self.classification.groups:\n",
        "        elif test not in self.classification.groups:\n",
    ),
    Mutation(
        "report that a plugin makes in the controller for a test counts for none (open item 28)",
        "scheduler.py",
        "        elif self.classification is None or test not in self.classification.groups:\n",
        "        else:\n",
    ),
    Mutation(
        "failures of a test not closed when it has ended, so that in a parallel run a later test with its node id takes them back when it is run again (open item 28)",
        "scheduler.py",
        "        self._failures.start(self._collections[node][item_index])\n",
        "",
    ),
    Mutation(
        "test between two of its attempts taken for one that has not started, so that a crash there gives no crash item (open item 28)",
        "scheduler.py",
        "        self._failures.add(self.classification.groups[test], test, report)\n",
        "        self._failures.add(self.classification.groups[test], test, report)\n"
        '        if report.when == "teardown":\n'
        "            self._started.discard(test)\n",
    ),
    # scheduler.py: stops and crashes
    Mutation(
        "verdicts written after pytest-xdist has shut the workers down",
        "scheduler.py",
        "            if self._stopping:\n"
        "                return  # the run ends: a test released by the shutdown command is to find no verdict\n",
        "",
    ),
    Mutation(
        "run taken for one that ends as soon as one worker is shutting down",
        "scheduler.py",
        "        return all(node.shutting_down for node in self.nodes) or any(\n",
        "        return any(node.shutting_down for node in self.nodes) or any(\n",
    ),
    Mutation(
        "parked worker that went down not taken for a sign that the run ends",
        "scheduler.py",
        " or any(\n"
        "            node.shutting_down and sent and self._wave[sent[0]] > self._current for node, sent in self._sent.items()\n"
        "        )\n",
        "\n",
    ),
    Mutation(
        "of several parked workers only the last asked whether it went down",
        "scheduler.py",
        "            node.shutting_down and sent and self._wave[sent[0]] > self._current for node, sent in self._sent.items()\n",
        "            node.shutting_down and sent and self._wave[sent[0]] > self._current for node, sent in list(self._sent.items())[-1:]\n",
    ),
    Mutation(
        "barrier passed without a verdict while the run is ending, so a parked test gets its next item",
        "scheduler.py",
        "            if self._stopping:\n"
        "                return  # the run ends: a test released by the shutdown command is to find no verdict\n"
        "            self._current += 1\n"
        "            if self._current < len(self._unfinished):\n",
        "            stopping = self._stopping\n"
        "            self._current += 1\n"
        "            if self._current < len(self._unfinished) and not stopping:\n",
    ),
    Mutation(
        "crash item not returned",
        "scheduler.py",
        "        return crash_item\n",
        "        return None\n",
    ),
    Mutation(
        "crash item returned for a test of a blocked wave",
        "scheduler.py",
        " or self._state.blocked_by(self.classification.waves[wave]) is not None:\n",
        ":\n",
    ),
    Mutation(
        "crash item is the last item the worker was sent, not the first",
        "scheduler.py",
        "        test = self._collections[node][sent[0]]\n",
        "        test = self._collections[node][sent[-1]]\n",
    ),
    Mutation(
        "wave of the crash item taken from the last item the worker was sent, so that a crash in the last test of a wave gives none",
        "scheduler.py",
        "        wave = self._wave[sent[0]]\n",
        "        wave = self._wave[sent[-1]]\n",
    ),
    Mutation(
        "crash item returned for a test that has not started",
        "scheduler.py",
        "        if test not in self._started:\n"
        "            return None  # the worker went down before it started the test, which never ran\n",
        "",
    ),
    Mutation(
        "crash item returned for a test that the stop of its group skipped",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):\n"
        "            return None  # the stop of its group skipped the test, which never ran\n",
        "",
    ),
    Mutation(
        "crash item withheld for the test that stopped its group",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):\n",
        "        if group in self.classification.stops and self._failures.first(group) is not None:\n",
    ),
    Mutation(
        "crash item looked up among the stops of any group of the same wave and key (open item 23)",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):",
        "        same = [other for other in self.classification.stops if (other.wave, other.key) == (group.wave, group.key)]\n"
        "        if next((first for other in same if (first := self._failures.first(other))), None) not in (None, test):",
    ),
    Mutation(
        "crash item looked up among the stops of the groups of the same kind and key in any wave",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):",
        "        same = [group._replace(wave=name) for name in self.classification.waves]\n"
        "        same = [other for other in same if other in self.classification.stops]\n"
        "        if next((first for other in same if (first := self._failures.first(other))), None) not in (None, test):",
    ),
    Mutation(
        "crash item looked up among the stops of any wave for a group by module only",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):\n",
        '        stops = [stop for stop in self.classification.stops if stop == group or (group.kind == "module" and stop[1:] == group[1:])]\n'
        "        if any(self._failures.first(stop) not in (None, test) for stop in stops):\n",
    ),
    Mutation(
        "crash item withheld in a group that does not stop if a group of another kind with its key stops (open item 23)",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):\n",
        "        if group[::2] in [other[::2] for other in self.classification.stops] and self._failures.first(group) not in (None, test):\n",
    ),
    Mutation(
        "crash item returned for a test that the stop of its group skips in another file than that of the failed test",
        "scheduler.py",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test):\n",
        "        if group in self.classification.stops and self._failures.first(group) not in (None, test) and (\n"
        "            self._failures.first(group).partition('::')[0] == test.partition('::')[0]\n"
        "        ):\n",
    ),
    Mutation(
        "crash in the second attempt of a test gives no crash item (open item 28)",
        "scheduler.py",
        "        self._started.add(nodeid)\n",
        "        self._started.symmetric_difference_update({nodeid})\n",
    ),
    # scheduler.py: what a plugin that asks for a rerun of a crashed test reaches in pytest_handlecrashitem (open item 22)
    Mutation(
        "rerun plugin finds no configuration on the scheduler (config not kept)",
        "scheduler.py",
        "        self.config = config\n",
        "",
    ),
    Mutation(
        "rerun of a crashed test accepted without taking the test back (mark_test_pending returns instead of raising)",
        "scheduler.py",
        "    def mark_test_pending(self, item: str) -> None:\n",
        "    def mark_test_pending(self, item: str) -> None:\n        return\n",
    ),
    Mutation(
        "rerun asked of a scheduler that has no mark_test_pending (mark_test_pending missing)",
        "scheduler.py",
        "    def mark_test_pending(self, item: str) -> None:\n",
        "    def _mark_test_pending(self, item: str) -> None:\n",
    ),
    # channel.py
    Mutation(
        "path of the channel relative where that of tempfile is, as with TMPDIR=. before Python 3.12",
        "channel.py",
        'os.path.abspath(tempfile.mkdtemp(prefix="pytest-waves-"))',
        'tempfile.mkdtemp(prefix="pytest-waves-")',
    ),
    Mutation(
        "files of the channel beside its directory, where they stay",
        "channel.py",
        'self._directory = _files.join(directory, "")',
        "self._directory = _files.join(directory)",
    ),
    Mutation(
        "configuration error of a worker read as nothing",
        "channel.py",
        '        if "error" in value:\n            raise pytest.UsageError(value["error"])\n',
        '        if "error" in value:\n            return None\n',
    ),
    Mutation(
        "file of the channel written in place, not renamed",
        "channel.py",
        '        unfinished = f"{file}.tmp"\n',
        "        unfinished = file\n",
    ),
    Mutation(
        "file of the channel written with Path.write_text, which a conftest can have replaced for a while",
        "channel.py",
        '        with _files.open(unfinished, "w", encoding="utf-8") as text:\n'
        "            text.write(dumps(value))\n",
        '        Path(unfinished).write_text(dumps(value), encoding="utf-8")\n',
    ),
    Mutation(
        "file of the channel written with the open that is there then, which a conftest can have replaced for a while",
        "channel.py",
        "        with _files.open(unfinished, ",
        "        with open(unfinished, ",
    ),
    Mutation(
        "file of the channel written with json.dumps, which a conftest can have replaced for a while",
        "channel.py",
        "            text.write(dumps(value))\n",
        '            text.write(__import__("json").dumps(value))\n',
    ),
    Mutation(
        "file of the channel renamed with the os.replace that is there then, which a conftest can have replaced for a while",
        "channel.py",
        "        _files.replace(unfinished, file)\n",
        "        os.replace(unfinished, file)\n",
    ),
    Mutation(
        "all workers write the same file",
        "channel.py",
        'classification-{worker}.json"',
        'classification.json"',
    ),
    Mutation(
        "waves_continue_on_failure lost in the channel",
        "channel.py",
        'frozenset(value["continue_on_failure"])',
        "frozenset()",
    ),
    Mutation(
        "kind of the group lost in the channel",
        "channel.py",
        "groups = {nodeid: Group(*group) for nodeid, group",
        'groups = {nodeid: Group(group[0], "module", group[2]) for nodeid, group',
    ),
    Mutation(
        "groups that stop lost in the channel",
        "channel.py",
        'stops = frozenset(Group(*group) for group in value["stops"])',
        "stops = frozenset()",
    ),
    Mutation(
        "verdict to block written without the wave that caused the block",
        "channel.py",
        '{"blocked_by": blocked_by}',
        '{"blocked_by": None}',
    ),
    Mutation(
        "verdict read as one to run, whatever it says",
        "channel.py",
        'Verdict(value["blocked_by"])',
        "Verdict(None)",
    ),
    Mutation(
        "missing verdict read as one to run",
        "channel.py",
        "return None if value is None else Verdict(",
        "return Verdict(None) if value is None else Verdict(",
    ),
    Mutation(
        "file of the channel read with Path.read_text, which a fixture that is still set up can have replaced",
        "channel.py",
        '            with _files.open(file, encoding="utf-8") as text:\n'
        "                return loads(text.read())\n",
        '            return loads(Path(file).read_text(encoding="utf-8"))\n',
    ),
    Mutation(
        "file of the channel read with the open that is there then, which a fixture that is still set up can have replaced",
        "channel.py",
        "            with _files.open(file, ",
        "            with open(file, ",
    ),
    Mutation(
        "open of the channel held by a name of its module, where pyfakefs finds it",
        "channel.py",
        "_files = SimpleNamespace(open=open, ",
        "_open = open\n_files = SimpleNamespace(open=lambda *args, **options: _open(*args, **options), ",
    ),
    Mutation(
        "file of the channel read with json.loads, which a fixture that is still set up can have replaced",
        "channel.py",
        "                return loads(text.read())\n",
        '                return __import__("json").loads(text.read())\n',
    ),
    Mutation(
        "path of a verdict joined when a worker reads it, by the os.path.join that a fixture that is still set up can have replaced",
        "channel.py",
        'return f"{self._directory}verdict-{wave}.json"',
        'return self.directory / f"verdict-{wave}.json"',
    ),
    Mutation(
        "directory of the channel joined with the os.path.join that is there then, which a conftest can have replaced for a while",
        "channel.py",
        'self._directory = _files.join(directory, "")',
        'self._directory = os.path.join(directory, "")',
    ),
    Mutation(
        "path of a classification joined when it is used, by the os.path.join that a conftest can have replaced for a while",
        "channel.py",
        'return f"{self._directory}classification-{worker}.json"',
        'return self.directory / f"classification-{worker}.json"',
    ),
    Mutation(
        "path of a verdict no text but a Path, whose methods and whose os.name a fixture that is still set up can have replaced",
        "channel.py",
        'return f"{self._directory}verdict-{wave}.json"',
        'return Path(f"{self._directory}verdict-{wave}.json")',
    ),
    Mutation(
        "verdicts of all waves written into one file",
        "channel.py",
        '{self._directory}verdict-{wave}.json"',
        '{self._directory}verdict.json"',
    ),
    Mutation(
        "channel not removed",
        "channel.py",
        "        shutil.rmtree(self.directory, ignore_errors=True)\n",
        "        pass\n",
    ),
    # classify.py: what the plan, the reason of a stop and the error for a group that disagrees call a group (open item 23)
    Mutation(
        "plan, reason and error do not tell a file group from the module group of the same key (open item 23)",
        "classify.py",
        '_TITLES = {"name": "named group", "file": "file group"}',
        '_TITLES = {"name": "named group"}',
    ),
    Mutation(
        "plan, reason and error do not tell a named group from the module group of the same key (open item 23)",
        "classify.py",
        '_TITLES = {"name": "named group", "file": "file group"}',
        '_TITLES = {"file": "file group"}',
    ),
    # classify.py: the run that is left alone, the configuration errors
    Mutation(
        "every run is classified, none is left alone",
        "classify.py",
        "    if not (waves or default or continue_on_failure or any(_has_marker(item) for item in items)):\n"
        "        return None\n",
        "",
    ),
    Mutation(
        "wave_group marker alone does not make the run one to classify",
        "classify.py",
        ' or item.get_closest_marker("wave_group") is not None',
        "",
    ),
    Mutation(
        "only the markers written on the test itself make the run one to classify, not those of its class or module",
        "classify.py",
        '    return item.get_closest_marker("wave") is not None or item.get_closest_marker("wave_group") is not None\n',
        '    return any(mark.name in ("wave", "wave_group") for mark in item.own_markers)\n',
    ),
    Mutation(
        'a run whose tests have "wave" or "wave_group" among their keywords is classified, also when that is the name of a directory, of a parametrized case or of an attribute of the function',
        "classify.py",
        '    return item.get_closest_marker("wave") is not None or item.get_closest_marker("wave_group") is not None\n',
        '    return "wave" in item.keywords or "wave_group" in item.keywords\n',
    ),
    Mutation(
        "wave declared twice accepted",
        "classify.py",
        "        if waves.count(name) > 1:",
        "        if False:",
    ),
    Mutation(
        "only the first declared wave checked for being declared twice",
        "classify.py",
        "    for name in waves:\n",
        "    for name in waves[:1]:\n",
    ),
    Mutation(
        "only the last declared wave checked for being declared twice",
        "classify.py",
        "    for name in waves:\n"
        "        if waves.count(name) > 1:\n",
        "    for name in waves[-1:]:\n"
        "        if waves.count(name) > 1:\n",
    ),
    Mutation(
        "wave names in the settings not checked",
        "classify.py",
        '            if name not in waves:\n                raise pytest.UsageError(f"{setting}',
        '            if False:\n                raise pytest.UsageError(f"{setting}',
    ),
    Mutation(
        "an undeclared wave in waves_default accepted when every selected test has a wave marker",
        "classify.py",
        '    settings = {"waves_default": [default] if default else [], "waves_continue_on_failure": continue_on_failure}\n',
        '    needed = default and any(item.get_closest_marker("wave") is None for item in items)\n'
        '    settings = {"waves_default": [default] if needed else [], "waves_continue_on_failure": continue_on_failure}\n',
    ),
    Mutation(
        "an undeclared wave in waves_continue_on_failure accepted when no test is selected",
        "classify.py",
        '            if name not in waves:\n                raise pytest.UsageError(f"{setting}',
        '            if name not in waves and (items or setting == "waves_default"):\n'
        '                raise pytest.UsageError(f"{setting}',
    ),
    Mutation(
        "of the waves in waves_continue_on_failure only the last checked for being declared",
        "classify.py",
        "        for name in names:\n",
        "        for name in names[-1:]:\n",
    ),
    Mutation(
        "wave name in the marker not checked",
        "classify.py",
        "    if marker.args[0] not in waves:",
        "    if False:",
    ),
    Mutation(
        "test without a wave marker put in the first wave, not the default",
        "classify.py",
        "        return default\n",
        "        return waves[0]\n",
    ),
    Mutation(
        "wave of a test given by the marker farthest from it, such as that of its module, not by the closest",
        "classify.py",
        '    marker = item.get_closest_marker("wave")\n',
        '    marker = next(reversed([*item.iter_markers("wave")]), None)\n',
    ),
    Mutation(
        "wave marker with a keyword accepted",
        "classify.py",
        "    if len(marker.args) != 1 or marker.kwargs or not isinstance(marker.args[0], str):",
        "    if len(marker.args) != 1 or not isinstance(marker.args[0], str):",
    ),
    Mutation(
        "wave_group marker with a name and a keyword other than stop_on_failure accepted",
        "classify.py",
        "    elif len(marker.args) == 1 and not keywords and isinstance(marker.args[0], str):\n"
        '        return "name"',
        '    elif len(marker.args) == 1 and isinstance(marker.args[0], str):\n        return "name"',
    ),
    Mutation(
        "any value of by accepted",
        "classify.py",
        ' and marker.kwargs["by"] in ("module", "class", "function")',
        "",
    ),
    Mutation(
        "wave_group(by=None) accepted as the default grouping by module",
        "classify.py",
        '    elif not marker.args and keywords == {"by"} and marker.kwargs["by"] in ("module", "class", "function"):\n'
        '        by = marker.kwargs["by"]\n',
        '    elif not marker.args and keywords == {"by"} and marker.kwargs["by"] in (None, "module", "class", "function"):\n'
        '        by = marker.kwargs["by"] or "module"\n',
    ),
    Mutation(
        "by=None beside stop_on_failure accepted as the default grouping by module",
        "classify.py",
        '    if marker is None:\n        by = "module"\n',
        '    if marker is None or (not marker.args and len(marker.kwargs) > 1 and marker.kwargs.get("by", "") is None):\n'
        '        by = "module"\n',
    ),
    Mutation(
        "marker in the error of its form given without its keywords",
        "classify.py",
        '    arguments += [f"{name}={value!r}" for name, value in marker.kwargs.items()]\n',
        "",
    ),
    Mutation(
        "the error for the keyword on what a plugin collects in a class does not show the marker",
        "classify.py",
        'not on {holder.nodeid}: {_written(marker)}"',
        'not on {holder.nodeid}: "',
    ),
    # classify.py: the groups
    Mutation(
        "kind of a named group dropped, so one with the name of a module is that module",
        "classify.py",
        '        return "name", marker.args[0]\n',
        '        return "module" if marker.args[0].endswith(".py") else "name", marker.args[0]\n',
    ),
    Mutation(
        "group of a test given by the marker farthest from it, such as that of its module, not by the closest",
        "classify.py",
        '    marker = item.get_closest_marker("wave_group")\n'
        "    # Either form may have",
        '    marker = next(reversed([*item.iter_markers("wave_group")]), None)\n'
        "    # Either form may have",
    ),
    Mutation(
        "xdist_group marker taken as the group name of a test without a wave_group marker",
        "classify.py",
        '    if marker is None:\n        by = "module"\n',
        "    if marker is None:\n"
        '        label = item.get_closest_marker("xdist_group")\n'
        "        if label is not None:\n"
        '            return "name", str(label.args[0] if label.args else label.kwargs.get("name", "default"))\n'
        '        by = "module"\n',
    ),
    Mutation(
        "function key is the node id, so each parametrized case is a group",
        "classify.py",
        '            return "function", f"{item.parent.nodeid}::{item.originalname}"',
        '            return "function", item.nodeid',
    ),
    Mutation(
        "function key cut from the node id at the first '[', so the functions below a directory with a '[' in its name are one group",
        "classify.py",
        '            return "function", f"{item.parent.nodeid}::{item.originalname}"\n',
        '            return "function", item.nodeid.partition("[")[0]\n',
    ),
    Mutation(
        "function key cut at the first '[' after the path of the module, so the functions of a class with a '[' in its name are one group",
        "classify.py",
        '            return "function", f"{item.parent.nodeid}::{item.originalname}"\n',
        '            path, _, names = item.nodeid.partition("::")\n'
        '            return "function", f"{path}::{names.split(\'[\', 1)[0]}"\n',
    ),
    Mutation(
        "function key made from the qualified name of the Python function, so a test method inherited by two classes is one group",
        "classify.py",
        '            return "function", f"{item.parent.nodeid}::{item.originalname}"\n',
        '            return "function", "::".join([item.nodeid.split("::", 1)[0], *item.function.__qualname__.split(".")])\n',
    ),
    Mutation(
        "function key made from the __name__ of the function object, so decorated functions form one group",
        "classify.py",
        '{item.originalname}"',
        '{item.function.__name__}"',
    ),
    Mutation(
        "function key of a test that another plugin collects is the node id of what is around it, so its tests are one group",
        "classify.py",
        '        return "function", item.nodeid\n',
        '        return "function", item.parent.nodeid\n',
    ),
    Mutation(
        "class key cut from the node id",
        "classify.py",
        '            return "class", cls.nodeid',
        '            return "class", item.nodeid.rsplit("::", 1)[0]',
    ),
    Mutation(
        "class key made from the qualified name of the Python class, so a nested class inherited by two classes is one group",
        "classify.py",
        '            return "class", cls.nodeid\n',
        '            return "class", "::".join([item.nodeid.split("::", 1)[0], *cls.obj.__qualname__.split(".")])\n',
    ),
    Mutation(
        "by=class takes the outermost class",
        "classify.py",
        "        cls = item.getparent(pytest.Class)\n        if cls is not None:",
        "        cls = next((node for node in item.listchain() if isinstance(node, pytest.Class)), None)\n"
        "        if cls is not None:",
    ),
    Mutation(
        "by=class makes a group of each function outside a class",
        "classify.py",
        '            return "class", cls.nodeid\n',
        '            return "class", cls.nodeid\n        return "function", item.nodeid\n',
    ),
    Mutation(
        "test that another plugin collects from a file grouped with the module of the same path (open item 23)",
        "classify.py",
        '    return ("module", module.nodeid) if module is not None else ("file", _file_key(item))',
        '    return ("module", module.nodeid) if module is not None else ("module", _file_key(item))',
    ),
    Mutation(
        "kind decided by a pytest.File above the test, not a pytest.Module, so the check of a module joins its group",
        "classify.py",
        "    module = _outermost(item, pytest.Module)\n    return (",
        "    module = _outermost(item, pytest.File)\n    return (",
    ),
    Mutation(
        "kind decided by the collector right above the test, so the methods of a class are a file group",
        "classify.py",
        "    module = _outermost(item, pytest.Module)\n    return (",
        "    module = item.parent if isinstance(item.parent, pytest.Module) else None\n    return (",
    ),
    Mutation(
        "kind decided by the type of the test, not the collector above it (open item 23)",
        "classify.py",
        "    module = _outermost(item, pytest.Module)\n    return (",
        '    of_module = isinstance(item, pytest.Function) or type(item).__module__ == "_pytest.doctest"\n'
        "    module = _outermost(item, pytest.Module) if of_module else None\n"
        "    return (",
    ),
    Mutation(
        "a package above the test taken for a module, so the check of a module in a package joins its group (open item 23)",
        "classify.py",
        "    module = _outermost(item, pytest.Module)\n    return (",
        "    module = _outermost(item, pytest.File if item.getparent(pytest.Package) else pytest.Module)\n"
        "    return (",
    ),
    Mutation(
        "file group keyed by the collector right above its test, so the collectors of a file split it (open item 23)",
        "classify.py",
        "        return file.nodeid",
        "        return item.parent.nodeid",
    ),
    Mutation(
        "file group key cut at the last '::', so a test named like ruff::format leaves its file group (open item 23)",
        "classify.py",
        "        return file.nodeid",
        '        return item.nodeid.rsplit("::", 1)[0]',
    ),
    Mutation(
        "an item under the root directory joins the items under the session (open item 23)",
        "classify.py",
        '    return above if item.nodeid.startswith(f"{above}::") else item.nodeid.split("::", 1)[0]',
        '    return above.removeprefix(".") if item.nodeid.startswith(f"{above}::") else item.nodeid.split("::", 1)[0]',
    ),
    Mutation(
        "item under a package keyed by the path in its node id, so a package such as api::v1 is cut at its '::' (open item 28)",
        "classify.py",
        "item.getparent(pytest.Directory)",
        "item.getparent(pytest.Dir)",
    ),
    Mutation(
        "module group keyed by the node id of a test up to its first '::', so the modules of a directory such as api::v1 are one group (open item 28)",
        "classify.py",
        '("module", module.nodeid)',
        '("module", item.nodeid.split("::", 1)[0])',
    ),
    Mutation(
        "module group keyed by the closest pytest.Module, so a describe block is a group of its own (open item 28)",
        "classify.py",
        "    module = _outermost(item, pytest.Module)\n    return (",
        "    module = item.getparent(pytest.Module)\n    return (",
    ),
    Mutation(
        "by=class outside a class gives a function in a describe block the group of the block, not that of the module (open item 28)",
        "classify.py",
        "    module = _outermost(item, pytest.Module)\n    return (",
        '    module = _outermost(item, pytest.Module) if by == "module" else item.getparent(pytest.Module)\n    return (',
    ),
    Mutation(
        "module group keyed by the outermost pytest.File, so the modules that a plugin makes in a file of its own are one group (open item 28)",
        "classify.py",
        '    return ("module", module.nodeid) if module is not None else ("file", _file_key(item))\n',
        '    return ("module", _outermost(item, pytest.File).nodeid) if module is not None else ("file", _file_key(item))\n',
    ),
    Mutation(
        "module group keyed by the path of its file from the root directory, not by the node id of the module (open item 28)",
        "classify.py",
        '    return ("module", module.nodeid) if module is not None else ("file", _file_key(item))\n',
        "    if module is not None:\n"
        '        path = os.path.relpath(module.path, item.config.rootpath).replace(os.sep, "/")\n'
        '        return "module", module.nodeid if path.startswith("..") else path\n'
        '    return "file", _file_key(item)\n',
    ),
    Mutation(
        "module group keyed by the path in the own node id of a test, where a plugin gives it one (open item 28)",
        "classify.py",
        '    return ("module", module.nodeid) if module is not None else ("file", _file_key(item))\n',
        "    if module is not None:\n"
        '        return "module", module.nodeid if item.nodeid.startswith(f"{module.nodeid}::") else item.nodeid.split("::", 1)[0]\n'
        '    return "file", _file_key(item)\n',
    ),
    Mutation(
        "file group keyed by the node id of a test up to its first '::', so the files of a directory such as api::v1 are one group (open item 28)",
        "classify.py",
        "        return file.nodeid",
        '        return item.nodeid.split("::", 1)[0]',
    ),
    Mutation(
        "file group keyed by the closest pytest.File, so a file that a plugin makes in a file is a group of its own (open item 28)",
        "classify.py",
        "    file = _outermost(item, pytest.File)\n    if file",
        "    file = item.getparent(pytest.File)\n    if file",
    ),
    Mutation(
        "file group of a test in a collector of a file keyed by the closest pytest.File, not by the outermost (open item 28)",
        "classify.py",
        "    file = _outermost(item, pytest.File)\n    if file",
        "    file = _outermost(item, pytest.File) if isinstance(item.parent, pytest.File) else item.getparent(pytest.File)\n    if file",
    ),
    Mutation(
        "module group and file group keyed by the outermost collector, also of a file that a plugin collects in another (open item 28)",
        "classify.py",
        "    return next((one for one in chain if isinstance(one, kind) and one.path == file.path), None)\n",
        "    return next((one for one in chain if isinstance(one, kind)), None)\n",
    ),
    Mutation(
        "group of a collector to which a plugin gives an equal path of its own not that of the module or the file around it (open item 28)",
        "classify.py",
        "    return next((one for one in chain if isinstance(one, kind) and one.path == file.path), None)\n",
        "    return next((one for one in chain if isinstance(one, kind) and one.path is file.path), None)\n",
    ),
    Mutation(
        "group of a file that a plugin collects in another of its name that of the one around it (open item 28)",
        "classify.py",
        "    return next((one for one in chain if isinstance(one, kind) and one.path == file.path), None)\n",
        "    return next((one for one in chain if isinstance(one, kind) and one.path.name == file.path.name), None)\n",
    ),
    Mutation(
        "a file that a plugin collects in a module, and that is no module, taken for a part of the module (open item 28)",
        "classify.py",
        "    file = next((one for one in reversed(chain) if isinstance(one, pytest.File)), None)\n",
        "    file = next((one for one in reversed(chain) if isinstance(one, kind)), None)\n",
    ),
    Mutation(
        "a test asked for its file, which one of sybil does not know, so that a run with it ends with a crash (open item 28)",
        "classify.py",
        "    file = next((one for one in reversed(chain) if isinstance(one, pytest.File)), None)\n",
        "    file = node.getparent(pytest.File)\n",
    ),
    Mutation(
        "a test asked for its file, and one that knows none, as one of sybil, keyed by the path in its own node id (open item 28)",
        "classify.py",
        "    file = next((one for one in reversed(chain) if isinstance(one, pytest.File)), None)\n",
        "    file = node.getparent(pytest.File)\n"
        "    if file is None:\n"
        "        return None\n",
    ),
    Mutation(
        "kind decided by the module that a test gives when it is asked, so an example of sybil joins the group of the module (open item 28)",
        "classify.py",
        "    return next((one for one in chain if isinstance(one, kind) and one.path == file.path), None)\n",
        "    return next((one for one in chain if isinstance(one, kind) and one.path == file.path), node.getparent(pytest.Module) if kind is pytest.Module else None)\n",
    ),
    Mutation(
        "file group keyed by the path of its file from the root directory, not by the node id of the file (open item 28)",
        "classify.py",
        "    file = _outermost(item, pytest.File)\n"
        "    if file is not None:\n"
        "        return file.nodeid\n",
        "    file = _outermost(item, pytest.File)\n"
        "    if file is not None:\n"
        '        path = os.path.relpath(file.path, item.config.rootpath).replace(os.sep, "/")\n'
        '        return file.nodeid if path.startswith("..") else path\n',
    ),
    Mutation(
        "file group keyed by the path in the own node id of a test, where a plugin gives it one (open item 28)",
        "classify.py",
        "    file = _outermost(item, pytest.File)\n"
        "    if file is not None:\n"
        "        return file.nodeid\n",
        "    file = _outermost(item, pytest.File)\n"
        "    if file is not None:\n"
        '        return file.nodeid if item.nodeid.startswith(f"{file.nodeid}::") else item.nodeid.split("::", 1)[0]\n',
    ),
    Mutation(
        "test that a hook adds under a directory keyed by its node id up to the first '::', so api::v1 and api::v2 are one group (open item 28)",
        "classify.py",
        '    return above if item.nodeid.startswith(f"{above}::") else item.nodeid.split("::", 1)[0]',
        '    return item.nodeid.split("::", 1)[0]',
    ),
    Mutation(
        "test that a hook adds with a node id of its own keyed by the directory it is added under (open item 28)",
        "classify.py",
        '    return above if item.nodeid.startswith(f"{above}::") else item.nodeid.split("::", 1)[0]',
        "    return above",
    ),
    Mutation(
        "test that a hook adds with a node id of its own keyed by what stands before the last '::' in it, not before the first (open item 28)",
        "classify.py",
        'else item.nodeid.split("::", 1)[0]',
        'else item.nodeid.rsplit("::", 1)[0]',
    ),
    Mutation(
        "test that a hook adds under a directory keyed by the outermost directory above it, not by the closest (open item 28)",
        "classify.py",
        '    return above if item.nodeid.startswith(f"{above}::") else',
        "    directories = [node.nodeid for node in item.listchain() if isinstance(node, pytest.Directory)]\n"
        '    outermost = next((nodeid for nodeid in directories if nodeid not in ("", ".")), above)\n'
        '    return outermost if item.nodeid.startswith(f"{above}::") else',
    ),
    # classify.py: the stop of a group
    Mutation(
        "stop_on_failure accepted on its own, without a name or by",
        "classify.py",
        '    elif not marker.args and keywords == {"by"} and marker.kwargs["by"] in ("module", "class", "function"):\n'
        '        by = marker.kwargs["by"]\n',
        '    elif not marker.args and keywords <= {"by"} and marker.kwargs.get("by", "module") in ("module", "class", "function"):\n'
        '        by = marker.kwargs.get("by", "module")\n',
    ),
    Mutation(
        "values of stop_on_failure other than True and False accepted",
        "classify.py",
        "    if not isinstance(stop, bool):\n        raise _wrong_form(item, marker)\n",
        "",
    ),
    Mutation(
        "stop_on_failure=None accepted as if the keyword were not given",
        "classify.py",
        '    if marker is None or "stop_on_failure" not in marker.kwargs:\n',
        '    if marker is None or marker.kwargs.get("stop_on_failure") is None:\n',
    ),
    Mutation(
        "stop_on_failure=None accepted with by=module and by=class only",
        "classify.py",
        '    stop = marker.kwargs["stop_on_failure"]\n',
        '    stop = marker.kwargs["stop_on_failure"]\n'
        '    if stop is None and marker.kwargs.get("by") in ("module", "class"):\n'
        "        return False\n",
    ),
    Mutation(
        "stop_on_failure accepted with by=function",
        "classify.py",
        '    if marker.kwargs.get("by") == "function":\n',
        "    if False:\n",
    ),
    Mutation(
        "stop_on_failure=False accepted with by=function",
        "classify.py",
        '    if marker.kwargs.get("by") == "function":\n',
        '    if marker.kwargs.get("by") == "function" and stop:\n',
    ),
    Mutation(
        "a test without the keyword counts as stopping",
        "classify.py",
        '    if marker is None or "stop_on_failure" not in marker.kwargs:\n        return False\n',
        '    if marker is None or "stop_on_failure" not in marker.kwargs:\n        return True\n',
    ),
    Mutation(
        "stop_on_failure taken from a marker farther from the test where the closest has none",
        "classify.py",
        '    marker = item.get_closest_marker("wave_group")\n'
        '    if marker is None or "stop_on_failure" not in marker.kwargs:\n',
        '    marker = next((one for one in item.iter_markers("wave_group") if "stop_on_failure" in one.kwargs), None)\n'
        '    if marker is None or "stop_on_failure" not in marker.kwargs:\n',
    ),
    Mutation(
        "tests of a group that disagree on stop_on_failure accepted",
        "classify.py",
        '            raise _disagree(group, tests, "stop_on_failure")\n',
        "            pass\n",
    ),
    Mutation(
        "agreement on stop_on_failure checked per key, across waves, not per group",
        "classify.py",
        "    for group, tests in stop_values.items():\n        if len(tests) > 1:\n",
        "    for group, tests in stop_values.items():\n"
        "        tests = {stop: test for other, values in stop_values.items() if other[1:] == group[1:]"
        " for stop, test in values.items()}\n"
        "        if len(tests) > 1:\n",
    ),
    Mutation(
        "error for the tests of a group that disagree calls every group a group, so a named or a file group reads as the module group (open item 23)",
        "classify.py",
        'are in one {title(group)}, ',
        'are in one group, ',
    ),
    Mutation(
        "groups that stop not kept in the classification",
        "classify.py",
        "    stops = frozenset(group for group, tests in stop_values.items() if True in tests)\n",
        "    stops = frozenset()\n",
    ),
    # classify.py: whole-group selection (open item 21)
    Mutation(
        "whole-group selection: the tests that are not selected never classified",
        "classify.py",
        "    if collection is not None:\n"
        "        asking = {",
        "    if False:\n"
        "        asking = {",
    ),
    Mutation(
        "whole-group selection: a test that is not selected skipped for an error of its wave",
        "classify.py",
        "            group = Group(_wave(item, waves, default), *_group(item))\n            _stops(item)\n",
        "            try:\n                wave = _wave(item, waves, default)\n            except pytest.UsageError:\n                continue\n"
        "            group = Group(wave, *_group(item))\n            _stops(item)\n",
    ),
    Mutation(
        "whole-group selection: a test that is not selected skipped for a wave_group marker in a form not shown",
        "classify.py",
        "            group = Group(_wave(item, waves, default), *_group(item))\n            _stops(item)\n",
        "            try:\n                group = Group(_wave(item, waves, default), *_group(item))\n"
        "            except pytest.UsageError as error:\n"
        "                if \"wave_group marker\" in str(error):\n                    continue\n                raise\n"
        "            _stops(item)\n",
    ),
    Mutation(
        "whole-group selection: the errors of stop_on_failure of a test that is not selected not counted",
        "classify.py",
        "            _stops(item)\n",
        "",
    ),
    Mutation(
        "whole-group selection: the errors of the keyword of a test that is not selected not counted",
        "classify.py",
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group",
        "            try:\n"
        "                whole = _whole(item, group.kind)\n"
        "            except pytest.UsageError:\n"
        "                whole = False\n"
        "            whole_values.setdefault(group, {}).setdefault(whole, item.nodeid)\n"
        "            if group",
    ),
    Mutation(
        "whole-group selection: the agreement on stop_on_failure counts the tests that are not selected",
        "classify.py",
        "            _stops(item)\n",
        "            if len({*stop_values.get(group, {}), _stops(item)}) > 1:\n"
        "                raise _disagree(group, {**stop_values.get(group, {}), _stops(item): item.nodeid}, \"stop_on_failure\")\n",
    ),
    Mutation(
        "whole-group selection: the agreement on the keyword does not count the tests that are not selected",
        "classify.py",
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group",
        "            _whole(item, group.kind)\n"
        "            if group",
    ),
    Mutation(
        "whole-group selection: a class read for the group of its module counted for its own group as well, in a file that a plugin collects in another (open item 28)",
        "classify.py",
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n",
        "            left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n",
    ),
    Mutation(
        "whole-group selection: tests of a group that disagree on no_partial_selection accepted",
        "classify.py",
        "            raise _disagree(group, tests, _KEYWORD)\n",
        "            pass\n",
    ),
    Mutation(
        "whole-group selection: a disagreement on no_partial_selection counts only in a group that has a selected test",
        "classify.py",
        "        if len(tests) > 1:\n            raise _disagree(group, tests, _KEYWORD)\n",
        "        if len(tests) > 1 and group in groups.values():\n"
        "            raise _disagree(group, tests, _KEYWORD)\n",
    ),
    Mutation(
        "whole-group selection: a group that allows no partial selection kept nowhere",
        "classify.py",
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n",
        "    wholes = frozenset()\n",
    ),
    Mutation(
        "whole-group selection: a partial selection accepted",
        "classify.py",
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n",
        "            pass\n",
    ),
    Mutation(
        "whole-group selection: a partial selection refused in every group whose tests that are not selected are classified, whether it allows none or not",
        "classify.py",
        "        if group in wholes:\n",
        "        if True:\n",
    ),
    Mutation(
        "whole-group selection: the group of a test that is not selected taken by its key without its wave",
        "classify.py",
        "            group = Group(_wave(item, waves, default), *_group(item))\n            _stops(item)\n",
        "            kind_key = _group(item)\n"
        "            group = Group(next((g.wave for g in groups.values() if g[1:] == kind_key), _wave(item, waves, default)), *kind_key)\n"
        "            _stops(item)\n",
    ),
    Mutation(
        "whole-group selection: the group of a test that is not selected taken by its key without its kind",
        "classify.py",
        "            group = Group(_wave(item, waves, default), *_group(item))\n            _stops(item)\n",
        "            group = Group(_wave(item, waves, default), \"module\", _group(item)[1])\n            _stops(item)\n",
    ),
    Mutation(
        "whole-group selection: a value other than True or False accepted",
        "classify.py",
        "    if not isinstance(whole, bool):\n        raise _wrong_form(item, marker)\n",
        "",
    ),
    Mutation(
        "whole-group selection: no_partial_selection=None accepted as if the keyword were not given",
        "classify.py",
        "    if marker is None or _KEYWORD not in marker.kwargs:\n",
        "    if marker is None or marker.kwargs.get(_KEYWORD) is None:\n",
    ),
    Mutation(
        "whole-group selection: the keyword taken from a marker farther from the test where the closest has none",
        "classify.py",
        '    marker = item.get_closest_marker("wave_group")\n'
        "    if marker is None or _KEYWORD not in marker.kwargs:\n",
        '    marker = next((one for one in item.iter_markers("wave_group") if _KEYWORD in one.kwargs), None)\n'
        "    if marker is None or _KEYWORD not in marker.kwargs:\n",
    ),
    Mutation(
        "whole-group selection: the keyword accepted with a named group",
        "classify.py",
        '_NO_KEYWORD = {"name": "a named group", ',
        "_NO_KEYWORD = {",
    ),
    Mutation(
        'whole-group selection: the keyword accepted with by="function"',
        "classify.py",
        """"function": 'a group by="function"', """,
        "",
    ),
    Mutation(
        "whole-group selection: the keyword accepted on a file group (open item 23)",
        "classify.py",
        ', "file": "a file group"}',
        "}",
    ),
    Mutation(
        "whole-group selection: the keyword accepted on its own, without a name or by=",
        "classify.py",
        '    if marker is None:\n        by = "module"\n',
        '    if marker is None or (not marker.args and set(marker.kwargs) == {_KEYWORD}):\n        by = "module"\n',
    ),
    Mutation(
        "whole-group selection: the place of the keyword not checked",
        "classify.py",
        '    if kind == "module" and not _at_place(holder, item):\n',
        "    if False:\n",
    ),
    Mutation(
        "whole-group selection: the place of the keyword checked only for True",
        "classify.py",
        '    if kind == "module" and not _at_place(holder, item):\n',
        '    if kind == "module" and whole and not _at_place(holder, item):\n',
    ),
    Mutation(
        'whole-group selection: the place of the keyword checked for by="class" as well',
        "classify.py",
        '    if kind == "module" and not _at_place(holder, item):\n',
        '    if kind in ("module", "class") and not _at_place(holder, item):\n',
    ),
    Mutation(
        'whole-group selection: the place of the keyword checked only for by="module", not for by="class" outside a class',
        "classify.py",
        '    if kind == "module" and not _at_place(holder, item):\n',
        '    if marker.kwargs.get("by") == "module" and not _at_place(holder, item):\n',
    ),
    Mutation(
        "whole-group selection: the keyword asks for the group of the module also at a place that is an error (decision 16)",
        "classify.py",
        '        and ("module" not in by or _at_place(next(node.iter_markers_with_node("wave_group"))[0], node))\n',
        "",
    ),
    Mutation(
        "whole-group selection: the keyword asks for a group by class only at a place for the group of the module",
        "classify.py",
        '        and ("module" not in by or _at_place(next(node.iter_markers_with_node("wave_group"))[0], node))\n',
        '        and _at_place(next(node.iter_markers_with_node("wave_group"))[0], node)\n',
    ),
    Mutation(
        "whole-group selection: the place of the keyword that asks told by the farthest marker, as that of a directory, so that a part of the module passes",
        "classify.py",
        '        and ("module" not in by or _at_place(next(node.iter_markers_with_node("wave_group"))[0], node))\n',
        '        and ("module" not in by or _at_place([*node.iter_markers_with_node("wave_group")][-1][0], node))\n',
    ),
    Mutation(
        "whole-group selection: the keyword accepted on what a plugin collects inside a class (open item 28)",
        "classify.py",
        '    if kind == "class":\n',
        "    if False:\n",
    ),
    Mutation(
        "whole-group selection: the keyword on what a plugin collects inside a class refused only for True (open item 28)",
        "classify.py",
        '    if kind == "class":\n',
        '    if kind == "class" and whole:\n',
    ),
    Mutation(
        "whole-group selection: the keyword of a group by class refused above the class of a test in a describe block (open item 28)",
        "classify.py",
        "        if item.parent is not cls and cls in holder.listchain()[:-1]:",
        "        if item.parent is not cls:",
    ),
    Mutation(
        "whole-group selection: the keyword accepted in a class on a describe block inside another one and on its tests (open item 28)",
        "classify.py",
        "        if item.parent is not cls and cls in holder.listchain()[:-1]:",
        "        if item.parent.parent is cls and cls in holder.listchain()[:-1]:",
    ),
    Mutation(
        "whole-group selection: the keyword accepted in a class on a collector that is no pytest.Module and on its tests (open item 28)",
        "classify.py",
        "        if item.parent is not cls and cls in holder.listchain()[:-1]:\n",
        "        if isinstance(item.parent, pytest.Module) and cls in holder.listchain()[:-1]:\n",
    ),
    Mutation(
        "whole-group selection: the keyword accepted in a class on a test below a collector that is no pytest.Module (open item 28)",
        "classify.py",
        "        if item.parent is not cls and cls in holder.listchain()[:-1]:\n",
        "        inside = item.parent is not cls and cls in holder.listchain()[:-1]\n"
        "        if inside and (holder is not item or isinstance(item.parent, pytest.Module)):\n",
    ),
    Mutation(
        "whole-group selection: the place of the keyword in a class checked for pytest's own functions only (open item 28)",
        "classify.py",
        "        if item.parent is not cls and cls in holder.listchain()[:-1]:\n",
        "        if isinstance(item, pytest.Function) and item.parent is not cls and cls in holder.listchain()[:-1]:\n",
    ),
    Mutation(
        "whole-group selection: the place of the keyword in a class checked only in a class directly in the module (open item 28)",
        "classify.py",
        "        if item.parent is not cls and cls in holder.listchain()[:-1]:\n",
        "        if isinstance(cls.parent, pytest.Module) and item.parent is not cls and cls in holder.listchain()[:-1]:\n",
    ),
    Mutation(
        "whole-group selection: the error of the place in a class says to write the keyword on the outermost class above the test (open item 28)",
        "classify.py",
        "write it on the class, {cls.nodeid}, not on",
        "write it on the class, {_outermost(item, pytest.Class).nodeid}, not on",
    ),
    Mutation(
        "whole-group selection: a pytest.Module that a plugin makes in a file of its own refused as the place of the keyword (open item 28)",
        "classify.py",
        "    module = next(one for one in node.listchain() if isinstance(one, pytest.Module))",
        "    module = next(one for one in node.listchain() if isinstance(one, pytest.File))",
    ),
    Mutation(
        "whole-group selection: the keyword of a class inside a describe block judged by the class around the block (open item 28)",
        "classify.py",
        "        cls = item.getparent(pytest.Class)\n        if item.parent is not cls",
        "        cls = next(node for node in item.listchain() if isinstance(node, pytest.Class))\n"
        "        if item.parent is not cls",
    ),
    Mutation(
        "whole-group selection: only a method and a nested class refused as the place of the keyword",
        "classify.py",
        "    return holder is module or (holder.parent is module and isinstance(holder, (pytest.Item, pytest.Class)))\n",
        "    return not isinstance(holder.parent, pytest.Class)\n",
    ),
    Mutation(
        "whole-group selection: any collector directly in the module accepted as the place of the keyword",
        "classify.py",
        " and isinstance(holder, (pytest.Item, pytest.Class))",
        "",
    ),
    Mutation(
        "whole-group selection: the error of a class as the place does not say that the marker may come from a base class",
        "classify.py",
        '        note = " (the marker may come from a base class of it)" if isinstance(holder, pytest.Class) else ""\n',
        '        note = ""\n',
    ),
    Mutation(
        "whole-group selection: the error of any place says that the marker may come from a base class",
        "classify.py",
        '        note = " (the marker may come from a base class of it)" if isinstance(holder, pytest.Class) else ""\n',
        '        note = " (the marker may come from a base class of it)"\n',
    ),
    Mutation(
        "whole-group selection: a module checked whatever asks",
        "classify.py",
        '            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in known):\n',
        "            if modules:\n",
    ),
    Mutation(
        "whole-group selection: a class checked whatever asks",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        "            if classes:\n",
    ),
    Mutation(
        "whole-group selection: a class checked when a test directly in it asks for a group keyed by the module",
        "classify.py",
        '    return any(_asks(node, ("class",)) for node in asking)\n',
        '    return any(_asks(node, ("class",) if isinstance(node, pytest.Class) else ("module", "class")) for node in asking)\n',
    ),
    Mutation(
        "whole-group selection: a class never checked",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        "            if not classes:\n",
    ),
    Mutation(
        "whole-group selection: the tests of nested classes classified with a class that is checked",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = _tests(node, key, lambda child, key: True, collection)\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: the tests of the last class that is checked replace those found before, of the module and of other classes",
        "classify.py",
        "                for node in collection.of_class(classes):\n"
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        '                tests = [("class", test) for node in collection.of_class(classes) for test in _tests(node, key, _in_class, collection)]\n',
    ),
    Mutation(
        "whole-group selection: only the functions directly in a class are its tests, not the items of another plugin",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = [node] if isinstance(node, pytest.Item) else [\n"
        "                        test for test in _tests(node, key, _in_class, collection) if isinstance(test, pytest.Function) or test.parent is not node\n"
        "                    ]\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: a group by class checked with every object of the class, not only with that of the selected test (open item 28)",
        "plugin.py",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]\n",
        "        nodes = [node for same in objects.values() for node in same]\n",
    ),
    Mutation(
        "whole-group selection: of several objects of a class that hold selected tests, only the last checked (open item 28)",
        "plugin.py",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]\n",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders][-1:] or same[-1:]]\n",
    ),
    Mutation(
        "whole-group selection: of several objects of a class that hold selected tests, only the first checked (open item 28)",
        "plugin.py",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders] or same[-1:]]\n",
        "        nodes = [node for same in objects.values() for node in [one for one in same if id(one) in holders][:1] or same[-1:]]\n",
    ),
    Mutation(
        "whole-group selection: an object of a class that holds a selected test and has no report not looked at, where another reported (open item 28)",
        "plugin.py",
        "        holders = {id(self._that_reported(cls)) for cls in classes}\n",
        "        holders = {id(cls) for cls in classes}\n",
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, only that of the selected test read for what asks (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if ("class", key) in asking or _class_asks(key, [*classes], collection):\n',
    ),
    Mutation(
        "whole-group selection: the classes that are one group checked only if all of them ask (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if ("class", key) in asking or all(_class_asks(key, [one], collection) for one in collection.of_class(classes)):\n',
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, only those that ask classified, not all of them (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    if _class_asks(key, [node], collection):\n"
        '                        tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, only the first and the last read for what asks (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        "            both = collection.of_class(classes)\n"
        '            if ("class", key) in asking or _class_asks(key, [*both[:1], *both[-1:]], collection):\n',
    ),
    Mutation(
        "whole-group selection: of the classes that are one group, only the first and the last searched for the tests left out (open item 28)",
        "classify.py",
        "                for node in collection.of_class(classes):\n",
        "                found = collection.of_class(classes)\n"
        "                for node in dict.fromkeys((found[0], found[-1])):\n",
    ),
    Mutation(
        "whole-group selection: of the classes of the selected tests of a group only the first searched for the tests left out (open item 28)",
        "classify.py",
        "                for node in collection.of_class(classes):\n",
        "                for node in collection.of_class(classes[:1]):\n",
    ),
    Mutation(
        "whole-group selection: the tests of a describe block in a class not looked for in its group (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = [node] if isinstance(node, pytest.Item) else [child for child in collection.children(node) if isinstance(child, pytest.Item)]\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: the tests of a describe block in a class left out where a method asks and the class does not (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = [node] if isinstance(node, pytest.Item) else [\n"
        '                        test for test in _tests(node, key, _in_class, collection) if _asks(node, ("class",)) or test.parent is node\n'
        "                    ]\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: the tests of a class in a describe block classified with the class around the block (open item 28)",
        "classify.py",
        "            tests += _tests(child, key, inside, collection, read)\n",
        "            anything = inside if inside is _in_module else lambda child, key: True\n"
        "            tests += _tests(child, key, anything, collection, read)\n",
    ),
    Mutation(
        "whole-group selection: only the last collector that a plugin makes in a class searched for tests (open item 28)",
        "classify.py",
        "        if inside(child, key):\n",
        "        if inside(child, key):\n"
        "            others = [one for one in collection.children(node) if not isinstance(one, (pytest.Item, pytest.Class))]\n"
        "            if inside is _in_class and child in others[:-1]:\n"
        "                continue\n",
    ),
    Mutation(
        "whole-group selection: a class nested in a class that is checked collected for the check, though its tests do not count (open item 28)",
        "classify.py",
        "        if inside(child, key):\n"
        "            tests += _tests(child, key, inside, collection, read)\n",
        "        if inside(child, key):\n"
        "            tests += _tests(child, key, inside, collection, read)\n"
        "        elif inside is _in_class and isinstance(child, pytest.Collector):\n"
        "            collection.children(child)\n",
    ),
    Mutation(
        "whole-group selection: the tests directly in a class listed before those of the collectors in it (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    found = [node] if isinstance(node, pytest.Item) else sorted(_tests(node, key, _in_class, collection), key=lambda test: test.parent is not node)\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: what a plugin collects inside a class not checked with --collect-only and --waves-plan (open item 28)",
        "classify.py",
        '                    tests += [("class", test) for test in _tests(node, key, _in_class, collection)]\n',
        "                    runs = not (node.config.option.collectonly or node.config.option.waves_plan)\n"
        "                    found = [node] if isinstance(node, pytest.Item) else [\n"
        "                        test for test in _tests(node, key, _in_class, collection) if test.parent is node or runs\n"
        "                    ]\n"
        '                    tests += [("class", test) for test in found]\n',
    ),
    Mutation(
        "whole-group selection: the own marker of a class with a describe block not read for what asks (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key) and isinstance(child, pytest.Item)]\n",
    ),
    Mutation(
        "whole-group selection: the own marker of a class read only for a collector in it that is a pytest.Module, as a describe block is (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key) and isinstance(child, (pytest.Item, pytest.Module))]\n",
    ),
    Mutation(
        "whole-group selection: what asks in a class looked for in pytest's own functions only, not in the items of another plugin",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key) and isinstance(child, (pytest.Function, pytest.Collector))]\n",
    ),
    Mutation(
        "whole-group selection: the own marker of a class read for a nested class as for a describe block (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += [node if isinstance(child, pytest.Class) else child for child in collection.children(node)]\n",
    ),
    Mutation(
        "whole-group selection: the own marker of a class read only where no test is directly in it (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            children = [child for child in collection.children(node) if _in_class(child, key)]\n"
        "            nodes += [child for child in children if child.parent is node and isinstance(child, pytest.Item)] or children\n",
    ),
    Mutation(
        "whole-group selection: the own marker of a class read only where a plugin's collector is the first in it (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            children = collection.children(node)\n"
        "            nodes += [child for child in children if _in_class(child, key) and (isinstance(child, pytest.Item) or child is children[0])]\n",
    ),
    Mutation(
        "whole-group selection: the own marker of a class with a describe block asks also when it is for the group of the module (open item 28)",
        "classify.py",
        '    return any(_asks(node, ("class",)) for node in asking)\n',
        '    return any(_asks(node, ("module", "class") if isinstance(node, pytest.Class) else ("class",)) for node in asking)\n',
    ),
    Mutation(
        "whole-group selection: the own marker of a class read only in a class directly in the module (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key) and (isinstance(child, pytest.Item) or isinstance(node.parent, pytest.Module))]\n",
    ),
    Mutation(
        "whole-group selection: a describe block in a class collected to find out what asks (open item 28)",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += _tests(node, key, _in_class, collection)\n",
    ),
    Mutation(
        "whole-group selection: a test found twice named twice",
        "classify.py",
        "            left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n",
        "            left_out.setdefault(group, {}).setdefault((item.nodeid, id(item)), item)\n",
    ),
    Mutation(
        "whole-group selection: a test left out beside a selected one with its node id missed (open item 28)",
        "classify.py",
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = collection.place(test)\n",
        "    places = {item.nodeid for item in chosen}\n"
        "    for kind, test in tests:  # also another object of a selected test, as with --keep-duplicates\n"
        "        place = test.nodeid\n",
    ),
    Mutation(
        "whole-group selection: another object of a selected test counts as left out (--keep-duplicates, open item 28)",
        "classify.py",
        "        if place in places:\n"
        "            continue\n",
        "        if test in chosen:\n"
        "            continue\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts for none, so that a whole selection is refused (open item 28)",
        "classify.py",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n",
        "    replacing = Counter(item.nodeid for item in anew)\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts for each test with its node id, not for one (open item 28)",
        "classify.py",
        "        if replacing[test.nodeid]:\n            replacing[test.nodeid] -= 1\n            places[place] = test\n",
        "        if replacing[test.nodeid]:\n            places[place] = test\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts for one object of that test, not for the other (open item 28)",
        "classify.py",
        "        if replacing[test.nodeid]:\n            replacing[test.nodeid] -= 1\n            places[place] = test\n",
        "        if replacing[test.nodeid]:\n            replacing[test.nodeid] -= 1\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another known by its name, not by its node id (open item 28)",
        "classify.py",
        "        if replacing[test.nodeid]:\n",
        "        if replacing[test.nodeid] and test.name in {item.name for item in chosen}:\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts by its place as well, so for two tests of one node id (open item 28)",
        "classify.py",
        "    places = {collection.place(item): item for item in chosen if collection.listed(item)}  # one of several objects of a test\n",
        "    places = {collection.place(item): item for item in chosen}  # one of several objects of a test\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts for a selected one with its node id as well (open item 28)",
        "classify.py",
        "        if place in places:\n"
        "            continue\n"
        "        if replacing[test.nodeid]:\n"
        "            replacing[test.nodeid] -= 1\n"
        "            places[place] = test\n"
        "        else:\n"
        "            left_out.append((kind, test))\n",
        "        if replacing[test.nodeid]:\n"
        "            replacing[test.nodeid] -= 1\n"
        "            places[place] = test\n"
        "        elif place not in places:\n"
        "            left_out.append((kind, test))\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts for none where the first test of its name in the report is selected as well (open item 28)",
        "classify.py",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if collection.place(item) not in places)])\n",
    ),
    Mutation(
        "whole-group selection: a test that a hook puts in place of another counts for it only in a group by module or by class (open item 28)",
        "classify.py",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n",
        "    others = [item for item, group in selected if not collection.listed(item) and group.kind in in_groups]\n"
        "    replacing = Counter(item.nodeid for item in [*anew, *others])\n",
    ),
    Mutation(
        "whole-group selection: the tests that a hook gives in the report of another file told from those of their own by their places, so that a run of all is refused (open item 28)",
        "classify.py",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n",
        "    replacing = Counter(item.nodeid for item in chosen if not collection.listed(item))\n",
    ),
    Mutation(
        "whole-group selection: the tests of each collector that the check collects counted by their node ids, not only of one that no report lists (open item 28)",
        "plugin.py",
        "            if not self.listed(collector):\n"
        "                self._apart.add(_in_file(collector))\n",
        "            self._apart.add(_in_file(collector))\n",
    ),
    Mutation(
        "whole-group selection: every selected test counted by its node id where the check collected a module or a class that no report lists (open item 28)",
        "plugin.py",
        "        return bool(self._apart) and any(_in_file(one) in self._apart for one in item.listchain())\n",
        "        return bool(self._apart)\n",
    ),
    Mutation(
        "whole-group selection: a selected test in a copy of a file counted by its node id where the check collected the class in the file itself (open item 28)",
        "plugin.py",
        "        return bool(self._apart) and any(_in_file(one) in self._apart for one in item.listchain())\n",
        "        return bool(self._apart) and any(one.nodeid in {nodeid for nodeid, _ in self._apart} for one in item.listchain())\n",
    ),
    Mutation(
        "whole-group selection: a module or a class that no report lists taken for one that the report of the collector around it lists (open item 28)",
        "plugin.py",
        "        return self._last[place[:-1]] if len(place) > 1 and self._in_a_report(node) else None\n",
        "        return self._last.get(place[:-1]) if len(place) > 1 else None\n",
    ),
    Mutation(
        "whole-group selection: every selected test of a file counted by its node id where the check collected a class of the file that no report lists (open item 28)",
        "plugin.py",
        "        return bool(self._apart) and any(_in_file(one) in self._apart for one in item.listchain())\n",
        "        return bool(self._apart) and any(_file(one) in {file for _, file in self._apart} for one in item.listchain())\n",
    ),
    Mutation(
        "whole-group selection: a selected test counted by its node id alone where the check collected its class or its module, which no report lists (open item 28)",
        "classify.py",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n",
        "    replacing = Counter(item.nodeid for item in [*anew, *(item for item in chosen if not collection.listed(item))])\n"
        "    places = {place: item for place, item in places.items() if not collection.apart(item)}\n",
    ),
    Mutation(
        "whole-group selection: a selected test counted by its place and by its node id where the check collected its class or its module, which no report lists (open item 28)",
        "classify.py",
        "for item in chosen if collection.listed(item)}",
        "for item in chosen if collection.listed(item) or collection.apart(item)}",
    ),
    Mutation(
        "whole-group selection: two objects of a selected test (--keep-duplicates) counted for two tests with its node id where the check collected its class or its module, which no report lists (open item 28)",
        "classify.py",
        "    anew = [item for item in places.values() if collection.apart(item)]  # a report of the check lists each at another place\n",
        "    anew = [item for item in chosen if collection.listed(item) and collection.apart(item)]\n",
    ),
    Mutation(
        "whole-group selection: a test in a class inside the one that the check collected though no report lists it counted by its place alone (open item 28)",
        "plugin.py",
        "        return bool(self._apart) and any(_in_file(one) in self._apart for one in item.listchain())\n",
        "        return bool(self._apart) and any(_in_file(one) in self._apart for one in collectors_of_groups(item).values())\n",
    ),
    Mutation(
        "whole-group selection: only the module's pytestmark read for what asks",
        "classify.py",
        "        nodes += collection.children(node)\n",
        "        pass\n",
    ),
    Mutation(
        "whole-group selection: by=\"class\" in the module's pytestmark asks for nothing",
        "classify.py",
        '    if _child(key, node) is None and _asks(node, ("module", "class")):  # the module itself, not a pytest.Module in it\n',
        '    if _child(key, node) is None and _asks(node, ("module",)):\n',
    ),
    Mutation(
        "whole-group selection: by=\"class\" on a test directly in the module asks for nothing",
        "classify.py",
        '        if isinstance(child, pytest.Item) and _asks(child, ("module", "class")):\n',
        '        if isinstance(child, pytest.Item) and _asks(child, ("module",)):\n',
    ),
    Mutation(
        "whole-group selection: the markers of a class read before its object",
        "classify.py",
        "            try:\n"
        "                _ = collection.listed(child) and child.obj\n"
        "            except (Exception, Skipped, Failed):\n"
        '                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again\n',
        "",
    ),
    Mutation(
        "whole-group selection: a class whose markers cannot be read is an internal error, also where nothing asks (open item 28)",
        "classify.py",
        "            try:\n"
        "                _ = collection.listed(child) and child.obj\n"
        "            except (Exception, Skipped, Failed):\n"
        '                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again\n',
        "            _ = collection.listed(child) and child.obj\n",
    ),
    Mutation(
        "whole-group selection: a class whose object skips when it is read is an internal error (open item 28)",
        "classify.py",
        "except (Exception, Skipped, Failed):",
        "except (Exception, Failed):",
    ),
    Mutation(
        "whole-group selection: a class whose object fails with pytest.fail when it is read is an internal error (open item 28)",
        "classify.py",
        "except (Exception, Skipped, Failed):",
        "except (Exception, Skipped):",
    ),
    Mutation(
        "whole-group selection: the exceptions of pytest.skip and pytest.fail looked up in the functions that are there, which can be a plugin's own, where a class cannot be read (open item 28)",
        "classify.py",
        "            except (Exception, Skipped, Failed):\n",
        "            except (Exception, pytest.skip.Exception, pytest.fail.Exception):\n",
    ),
    Mutation(
        "whole-group selection: a class whose markers could not be read keeps its object, so its collection for the check does not fail (open item 28)",
        "classify.py",
        '                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again\n',
        "                pass\n",
    ),
    Mutation(
        "whole-group selection: what follows a class whose markers cannot be read is not looked at (open item 28)",
        "classify.py",
        '                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again\n',
        '                return _asks(child, ("module",))\n',
    ),
    Mutation(
        "whole-group selection: the classes after one whose markers cannot be read are not looked at, only the tests (open item 28)",
        "classify.py",
        '                child.__dict__.pop("_obj", None)  # pytest keeps the object first, and would not read its markers again\n',
        '                child.__dict__.pop("_obj", None)\n'
        '                return _asks(child, ("module",)) or any(isinstance(one, pytest.Item) and _asks(one, ("module", "class")) for one in nodes)\n',
    ),
    Mutation(
        "whole-group selection: the object of a class read anew for the check also where it could be read, so its markers count twice (open item 28)",
        "classify.py",
        "                _ = collection.listed(child) and child.obj\n",
        "                if collection.listed(child):\n"
        "                    _ = child.obj\n"
        "                    del child._obj\n",
    ),
    Mutation(
        "whole-group selection: the object of a unittest.TestCase not read, so its markers do not ask",
        "classify.py",
        "                _ = collection.listed(child) and child.obj\n",
        "                _ = type(child) is pytest.Class and collection.listed(child) and child.obj\n",
    ),
    Mutation(
        "whole-group selection: the object of a class whose tests a hook gives in its place read for the check, so that its markers come to the tests that are left out (open item 28)",
        "classify.py",
        "                _ = collection.listed(child) and child.obj\n",
        "                _ = child.obj\n",
    ),
    Mutation(
        "whole-group selection: by=\"class\" on a class directly in the module asks for the module's group",
        "classify.py",
        '            if _asks(child, ("module",)):\n',
        '            if _asks(child, ("module", "class")):\n',
    ),
    Mutation(
        "whole-group selection: the first class directly in the module decides whether the module is checked",
        "classify.py",
        '            if _asks(child, ("module",)):\n                return True\n',
        '            return _asks(child, ("module",))\n',
    ),
    Mutation(
        "whole-group selection: what asks in a module read only up to the first collector that a plugin makes in it",
        "classify.py",
        "    for child in (_child(key, one) for one in nodes):\n",
        "    for child in (_child(key, one) for one in nodes):\n"
        "        if child is not None and not isinstance(child, (pytest.Item, pytest.Class)):\n"
        "            return False\n",
    ),
    Mutation(
        "whole-group selection: what asks in a module looked for in pytest's own functions only, not in the items of another plugin",
        "classify.py",
        '        if isinstance(child, pytest.Item) and _asks(child, ("module", "class")):',
        '        if isinstance(child, pytest.Function) and _asks(child, ("module", "class")):',
    ),
    Mutation(
        "whole-group selection: any value of the keyword asks",
        "classify.py",
        " and marker.kwargs.get(_KEYWORD) is True\n",
        " and _KEYWORD in marker.kwargs\n",
    ),
    Mutation(
        "whole-group selection: any true value of the keyword asks",
        "classify.py",
        " and marker.kwargs.get(_KEYWORD) is True\n",
        " and bool(marker.kwargs.get(_KEYWORD))\n",
    ),
    Mutation(
        "whole-group selection: True on a marker of any kind asks",
        "classify.py",
        '        and marker.kwargs.get("by") in by\n',
        "",
    ),
    Mutation(
        "whole-group selection: what asks compared with the wave",
        "classify.py",
        "        marker is not None\n        and not marker.args\n",
        '        marker is not None\n        and node.get_closest_marker("wave") is None\n        and not marker.args\n',
    ),
    Mutation(
        "whole-group selection: what asks in a class compared with the wave of the selected test",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            waves = [item.get_closest_marker("wave") for item in items]\n'
        '            same = type("Same", (), {"__getattr__": lambda self, name: getattr(collection, name), "children": lambda self, node: [child for child in collection.children(node) if child.get_closest_marker("wave") in waves]})()\n'
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), same):\n',
    ),
    Mutation(
        "whole-group selection: a marker with a name beside by= asks (decision 21)",
        "classify.py",
        "        and not marker.args\n",
        "",
    ),
    Mutation(
        "whole-group selection: a marker with a keyword that is not shown asks (decision 21)",
        "classify.py",
        '        and set(marker.kwargs) <= {"by", "stop_on_failure", _KEYWORD}\n',
        "",
    ),
    Mutation(
        "whole-group selection: a marker with a value of stop_on_failure other than True or False asks (decision 21)",
        "classify.py",
        '        and isinstance(marker.kwargs.get("stop_on_failure", False), bool)\n',
        "",
    ),
    Mutation(
        "whole-group selection: only classes collected for the check",
        "classify.py",
        "            tests += _tests(child, key, inside, collection, read)\n",
        "            if isinstance(child, (pytest.Item, pytest.Class)):\n"
        "                tests += _tests(child, key, inside, collection, read)\n",
    ),
    Mutation(
        "whole-group selection: nested classes left out of the module's group",
        "classify.py",
        "            tests += _tests(child, key, inside, collection, read)\n",
        "            tests += [child] if isinstance(child, pytest.Item) else [test for test in collection.children(child) if isinstance(test, pytest.Item)]\n",
    ),
    Mutation(
        "whole-group selection: the error names every test left out",
        "classify.py",
        '    names = ", ".join(test.nodeid for test in tests[:5])\n    if len(tests) > 5:\n',
        '    names = ", ".join(test.nodeid for test in tests)\n    if False:\n',
    ),
    Mutation(
        "whole-group selection: the error names the tests left out without the number of the others",
        "classify.py",
        "        names += f\" and {others} other{'s' if others > 1 else ''}\"\n",
        "",
    ),
    Mutation(
        "whole-group selection: the error does not name the group",
        "classify.py",
        '        f"{title(group)} {group.key!r} of wave {group.wave!r} allows no partial selection',
        '        f"this group allows no partial selection',
    ),
    Mutation(
        "whole-group selection and files with one node id: a path in the error relative to the root directory, not to the directory of the run",
        "classify.py",
        "        relative = os.path.relpath(path, config.invocation_params.dir)\n",
        "        relative = os.path.relpath(path, config.rootpath)\n",
    ),
    Mutation(
        "whole-group selection: the module of a test taken as the closest pytest.Module, so a describe block is a place",
        "classify.py",
        "    module = next(one for one in node.listchain() if isinstance(one, pytest.Module))",
        "    module = node.getparent(pytest.Module)",
    ),
    Mutation(
        "whole-group selection: a package above the module taken for the module, so the keyword is refused in every module of a package",
        "classify.py",
        "    module = next(one for one in node.listchain() if isinstance(one, pytest.Module))",
        "    module = next(one for one in node.listchain() if isinstance(one, (pytest.Module, pytest.Package)))",
    ),
    Mutation(
        "whole-group selection: the module of a file that a plugin collects in another taken for the place of the keyword, not the module around it (decision 16)",
        "classify.py",
        "    module = next(one for one in node.listchain() if isinstance(one, pytest.Module))",
        "    module = _outermost(node, pytest.Module)",
    ),
    Mutation(
        "whole-group selection: a directory or a package above the module accepted as the place of the keyword",
        "classify.py",
        "    return holder is module or (holder.parent",
        "    return holder is module or isinstance(holder, pytest.Directory) or (holder.parent",
    ),
    Mutation(
        "whole-group selection: a selected test of a file group has the module of its path checked",
        "classify.py",
        '        for key, items in in_groups["module"].items():\n'
        "            modules = list(dict.fromkeys(_outermost(item, pytest.Module) for item in items))\n",
        '        files = [(group.key, [item]) for item, group in selected if group.kind == "file" and _outermost(item, pytest.File)]\n'
        '        for key, items in [*in_groups["module"].items(), *files]:\n'
        "            modules = list(dict.fromkeys(_outermost(item, pytest.File) for item in items))\n",
    ),
    Mutation(
        "whole-group selection: of two selected tests with one node id the first counts as left out (open item 28)",
        "classify.py",
        "    for item, group in selected:\n"
        "        if group.kind in in_groups:\n"
        "            in_groups[group.kind].setdefault(group.key, []).append(item)\n",
        "    for item, group in {item.nodeid: (item, group) for item, group in selected}.values():\n"
        "        if group.kind in in_groups:\n"
        "            in_groups[group.kind].setdefault(group.key, []).append(item)\n",
    ),
    Mutation(
        "whole-group selection: a marker with stop_on_failure=False written out asks for nothing (decision 21)",
        "classify.py",
        '        and isinstance(marker.kwargs.get("stop_on_failure", False), bool)\n',
        '        and marker.kwargs.get("stop_on_failure", True) is True\n',
    ),
    Mutation(
        "whole-group selection: a marker with name= as a keyword beside by= asks (decision 21)",
        "classify.py",
        '        and set(marker.kwargs) <= {"by", "stop_on_failure", _KEYWORD}\n',
        '        and set(marker.kwargs) <= {"name", "by", "stop_on_failure", _KEYWORD}\n',
    ),
    Mutation(
        "whole-group selection: a class checked when its own marker asks, though the closest marker of none of its tests does",
        "classify.py",
        '    return any(_asks(node, ("class",)) for node in asking)\n',
        '    return any(_asks(node, ("class",)) for node in [*asking, *(node for node in known if isinstance(node, pytest.Class))])\n',
    ),
    Mutation(
        "whole-group selection: the errors of the wave and of the form of a test that is not selected reported after a partial selection (decision 23)",
        "classify.py",
        "    left_out: dict[Group, dict[str, pytest.Item]] = {}\n"
        "    if collection is not None:\n"
        "        asking = {(group.kind, group.key) for group, tests in whole_values.items() if True in tests}\n"
        "        for kind, item in _not_selected(selected, asking, collection):\n"
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n",
        "    left_out: dict[Group, dict[str, pytest.Item]] = {}\n"
        "    late: list[pytest.UsageError] = []\n"
        "    if collection is not None:\n"
        "        asking = {(group.kind, group.key) for group, tests in whole_values.items() if True in tests}\n"
        "        for kind, item in _not_selected(selected, asking, collection):\n"
        "            try:\n"
        "                group = Group(_wave(item, waves, default), *_group(item))\n"
        "            except pytest.UsageError as error:\n"
        "                late.append(error)\n"
        "                continue\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n"
        "    if late:\n"
        "        raise late[0]\n",
    ),
    Mutation(
        "whole-group selection: the errors of the keyword of a selected test reported after a partial selection (decision 23)",
        "classify.py",
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = Group(wave, *_group(item))\n"
        "        if groups.setdefault(item.nodeid, group) != group:\n"
        "            raise _two_groups(item.nodeid, groups[item.nodeid], group)\n"
        "        selected.append((item, group))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        '            raise _disagree(group, tests, "stop_on_failure")\n'
        "    # The tests that are not selected, where they are classified: every error of their own markers\n"
        "    # counts, and their agreement on no_partial_selection, but not on stop_on_failure (decision 18).\n"
        "    left_out: dict[Group, dict[str, pytest.Item]] = {}\n"
        "    if collection is not None:\n"
        "        asking = {(group.kind, group.key) for group, tests in whole_values.items() if True in tests}\n"
        "        for kind, item in _not_selected(selected, asking, collection):\n"
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n",
        "    early: list[pytest.UsageError] = []\n"
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = Group(wave, *_group(item))\n"
        "        if groups.setdefault(item.nodeid, group) != group:\n"
        "            raise _two_groups(item.nodeid, groups[item.nodeid], group)\n"
        "        selected.append((item, group))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        try:\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "        except pytest.UsageError as error:\n"
        "            early.append(error)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        '            raise _disagree(group, tests, "stop_on_failure")\n'
        "    # The tests that are not selected, where they are classified: every error of their own markers\n"
        "    # counts, and their agreement on no_partial_selection, but not on stop_on_failure (decision 18).\n"
        "    left_out: dict[Group, dict[str, pytest.Item]] = {}\n"
        "    if collection is not None:\n"
        "        asking = {(group.kind, group.key) for group, tests in whole_values.items() if True in tests}\n"
        "        for kind, item in _not_selected(selected, asking, collection):\n"
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values.get(group, {}))\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n"
        "    if early:\n"
        "        raise early[0]\n",
    ),
    Mutation(
        "whole-group selection: the class in the error taken from the node id of the first test left out",
        "classify.py",
        "    parts = [argument, *(names or [])]\n",
        '    names = test.nodeid.split("::")[1:-1] if group.kind == "class" else names\n'
        "    parts = [argument, *(names or [])]\n",
    ),
    Mutation(
        "whole-group selection: the path in the error made from the key of the group and the root directory, not from the file of the test",
        "classify.py",
        "_argument(_from_run(config, path))",
        '_argument(_from_run(config, config.rootpath / group.key.partition("::")[0]))',
    ),
    Mutation(
        "whole-group selection: the path in the error that of the first test left out, not that of its file (open item 28)",
        "classify.py",
        "_argument(_from_run(config, path))",
        "_argument(_from_run(config, test.path))",
    ),
    Mutation(
        "whole-group selection: the name of the file in the command for its directory that of the path of the test (open item 28)",
        "classify.py",
        "_argument(path.name), ",
        "_argument(test.path.name), ",
    ),
    Mutation(
        "whole-group selection: the directory for the command that of the path of the test, not that of the file (open item 28)",
        "classify.py",
        "{_from_run(config, path.parent)}",
        "{_from_run(config, test.path.parent)}",
    ),
    Mutation(
        "whole-group selection: the file in the error taken as the closest pytest.File, such as a describe block (open item 28)",
        "classify.py",
        "    file = _first_file(collector, collection)  # not that of the test: a class that a plugin makes can have files in it\n",
        "    file = collector.getparent(pytest.File)  # not that of the test: a class that a plugin makes can have files in it\n",
    ),
    Mutation(
        "whole-group selection: the error names the path that a plugin gives a module in a file, not that of the file, by which pytest finds the module (open item 28)",
        "classify.py",
        "            if file is None or one.path != file.path and not collection.lists(file, one):\n",
        "            if file is None or one.path != file.path:\n",
    ),
    Mutation(
        "whole-group selection: the error names the file of the module in which a hook adds a test of another file, where pytest does not find that one (open item 28)",
        "classify.py",
        "            if file is None or one.path != file.path and not collection.lists(file, one):\n",
        "            if file is None:\n",
    ),
    Mutation(
        "whole-group selection: the error names the file of the module in which a hook adds a file of a plugin, where pytest does not find that one (open item 28)",
        "classify.py",
        "            if file is None or one.path != file.path and not collection.lists(file, one):\n",
        "            if file is None or isinstance(one, pytest.Module) and one.path != file.path and not collection.lists(file, one):\n",
    ),
    Mutation(
        "whole-group selection: the error names a file itself, not the one that includes it, where a hook adds that one in the module of another test (open item 28)",
        "classify.py",
        "            if file is None or one.path != file.path and not collection.lists(file, one):\n",
        "            if file is None or one.path != file.path and not collection.lists(next(above for above in node.listchain() if isinstance(above, pytest.File)), one):\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a module that a hook adds in a file and of which there is no file (open item 28)",
        "classify.py",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and one.path.exists():\n",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and (file is not None or one.path.exists()):\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a module that a hook adds in a directory and of which there is no file (open item 28)",
        "classify.py",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and one.path.exists():\n",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and (file is None or one.path.exists()):\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a file of a plugin that a hook adds in a directory and of which there is none (open item 28)",
        "classify.py",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and one.path.exists():\n",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and (one.path.exists() or not isinstance(one, pytest.Module)):\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory around one that a plugin collects as a file, not that one (open item 28)",
        "classify.py",
        "        if isinstance(one, pytest.File) and isinstance(one.path, Path) and one.path.exists():\n",
        "        if isinstance(one, pytest.File) and one.path.is_file():\n",
    ),
    Mutation(
        "whole-group selection: the error names a class after the path of a directory that a plugin collects as a file, after which pytest takes no names (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and collection.in_another(file):\n",
    ),
    Mutation(
        "whole-group selection: the error names a class with a path of its own after the path of a directory that a plugin collects as a file (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and (node.path.is_dir() or collection.in_another(file)):\n",
    ),
    Mutation(
        "whole-group selection: the error names a module after the path of a directory that a plugin collects as a file (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and (isinstance(node, pytest.Class) and file.path.is_dir() or collection.in_another(file)):\n",
    ),
    Mutation(
        "whole-group selection: the error names a class after the path of a file that is in another collector with that path, by which pytest does not find the class (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and file.path.is_dir():\n",
    ),
    Mutation(
        "whole-group selection: the error names a class after the path of a file in another collector with that path where the directory is the parent of both (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and (file.path.is_dir() or file.path == file.parent.path):\n",
    ),
    Mutation(
        "whole-group selection: the error has no names after the path of a file that the directory lists where a collector with that path is its parent (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and (file.path.is_dir() or file.path == file.parent.path or collection.in_another(file)):\n",
    ),
    Mutation(
        "whole-group selection: the error has names after the path of a file around which a plugin puts a collector with a name of its own (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path for one in self._way(file))\n",
        "        return any(one.name == file.name for one in self._way(file))\n",
    ),
    Mutation(
        "whole-group selection: the error has names after the path of a file of a plugin in a collector with that path, where a module in it has another (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if chain and (file.path.is_dir() or collection.in_another(node.getparent(pytest.Module) or file)):\n",
    ),
    Mutation(
        "whole-group selection: the error names a directory that a plugin collects as a module as if other tests ran as well (open item 28)",
        "classify.py",
        "    if chain and (file.path.is_dir() or collection.in_another(file)):\n",
        "    if file.path.is_dir() or collection.in_another(file):\n",
    ),
    Mutation(
        "whole-group selection: the error names a file itself, not the one that includes it, where a hook gives the copy in place of the class around it (open item 28)",
        "classify.py",
        "            if file is None or one.path != file.path and not collection.lists(file, one):\n",
        "            if file is None or one.path != file.path and not collection.name(one):\n",
    ),
    Mutation(
        "whole-group selection: the path of the file named as if it ran nothing else, where a hook gives its module another node id after the report (open item 28)",
        "classify.py",
        "            if file is None or one.path != file.path and not collection.lists(file, one):\n",
        "            if file is None or not collection.lists(file, one):\n",
    ),
    Mutation(
        "whole-group selection: the file in the error looked for above the test, not above the class, so that a file is named that a plugin makes in the class (open item 28)",
        "classify.py",
        "    file = _first_file(collector, collection)  # not that of the test: a class that a plugin makes can have files in it\n",
        "    file = _first_file(test, collection)  # not that of the test: a class that a plugin makes can have files in it\n",
    ),
    Mutation(
        "whole-group selection: the error gives the root directory for a class that a plugin makes in a directory with no file above it (open item 28)",
        "classify.py",
        "above = file or collector.getparent(pytest.Directory) or test.session",
        "above = file or test.session",
    ),
    Mutation(
        "whole-group selection: the directory in the error looked for above the test, not above the class, so that a directory is named that a plugin makes in the class (open item 28)",
        "classify.py",
        "collector.getparent(pytest.Directory)",
        "test.getparent(pytest.Directory)",
    ),
    Mutation(
        "whole-group selection: the error gives the directory above a package for a class that a plugin makes in the package with no file above it (open item 28)",
        "classify.py",
        "collector.getparent(pytest.Directory)",
        "collector.getparent(pytest.Dir)",
    ),
    Mutation(
        "whole-group selection: the error gives the path of the test, not that of its directory, for a class that a plugin makes with no file above it (open item 28)",
        "classify.py",
        "_argument(_from_run(config, path))",
        "_argument(_from_run(config, path if file else test.path))",
    ),
    Mutation(
        "whole-group selection: the error names the path of a file that a hook gives in the report of another directory, where pytest does not find it (open item 28)",
        "classify.py",
        "    elsewhere = collection.other_directory(group.kind, nodes, above.path)\n",
        "    elsewhere = None\n",
    ),
    Mutation(
        "whole-group selection: the error gives the path of a directory in whose report a hook gives the file as if no other tests ran (open item 28)",
        "classify.py",
        "    names = None if elsewhere else _names(nodes[0], collection)\n",
        "    names = _names(nodes[0], collection)\n",
    ),
    Mutation(
        "whole-group selection: the error names one of the directories in whose reports a hook gives a file, not the one around all (open item 28)",
        "plugin.py",
        "return Path(os.path.commonpath(directories)) if",
        "return directories[0] if",
    ),
    Mutation(
        "whole-group selection: the error names the directory in whose report a hook gives a test of a file beside it, which its path runs as well (open item 28)",
        "plugin.py",
        "            whole = holder is node\n",
        "            whole = True\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory in whose report a hook gives a collector that is in a file beside it, which its path runs as well (open item 28)",
        "plugin.py",
        "            whole = holder is node\n",
        "            whole = isinstance(node, pytest.Collector)\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory in whose report a hook gives a file, but not the one of its path, in whose report it is as well (open item 28)",
        "plugin.py",
        "            directories.append(lister.path)\n",
        "            directories += [lister.path] if lister.path != first.path.parent else []\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a file of which a hook gives a test in the report of a directory more than one level above it (open item 28)",
        "plugin.py",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))\n",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and lister.path in (path.parent, path.parent.parent))\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a file of which a hook gives a test in the report of a directory above it, which pytest collects on the way (open item 28)",
        "plugin.py",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))\n",
        "            elsewhere |= not found and whole\n",
    ),
    Mutation(
        "whole-group selection: two directories with no path around both, as on two drives, end the run with a crash, not with the error of the partial selection (open item 28)",
        "plugin.py",
        "        except ValueError:\n"
        "            return None\n",
        "        except KeyError:\n"
        "            return None\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a file beside which a hook gives a test of it with the path of a file of data, so that it is the run that failed (open item 28)",
        "plugin.py",
        "            found = first.path == by and lister.path == by.parent\n",
        "            found = lister.path == by.parent\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a module that a hook gives in the report of another directory, as if that path found it there as well (open item 28)",
        "plugin.py",
        "            found = first.path == by and lister.path == by.parent\n",
        "            found = first.path == by\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a module beside which a hook gives a class of it with a path of its own, which that path does not find (open item 28)",
        "plugin.py",
        "            by = Path(first.path) if whole and isinstance(first, pytest.File) else path  # of several files that include it, one will do\n",
        "            by = Path(first.path) if whole else path  # of several files that include it, one will do\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory around two files that include the module of the group, though either of them runs it (open item 28)",
        "plugin.py",
        "            by = Path(first.path) if whole and isinstance(first, pytest.File) else path  # of several files that include it, one will do\n",
        "            by = path\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory of a file in which a hook gives a module of another directory, though the path of the module runs it (open item 28)",
        "plugin.py",
        "            found = first.path == by and lister.path == by.parent\n",
        "            found = first.path == by and lister.path == path.parent\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory for the path of a test, and not for that of its file, so that it is the very run that failed (open item 28)",
        "plugin.py",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))\n",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and first.path.is_relative_to(lister.path) and lister.path != first.path.parent)\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory above a file of which a hook gives a test in another file of that directory, though the path of the file runs all (open item 28)",
        "plugin.py",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))\n",
        "            elsewhere |= not found and (whole or path.is_relative_to(lister.path))\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory where a hook gives a class of the module, which that directory runs alone (open item 28)",
        "plugin.py",
        "            whole = holder is node\n",
        "            whole = node in collectors_of_groups(node).values()\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a class that a hook gives in the report of another directory, which runs one of its two objects (open item 28)",
        "plugin.py",
        "            whole = holder is node\n",
        '            whole = holder is node and not (kind == "class" and first is node)\n',
    ),
    Mutation(
        "whole-group selection: the error names the directory of a module that leaves out a test of it in a file of another directory (open item 28)",
        "plugin.py",
        "            directories.append(lister.path)\n"
        "            holder = collectors_of_groups(node)[kind]\n",
        "            holder = collectors_of_groups(node)[kind]\n"
        "            directories += [lister.path] if holder is node or lister.path != _directory(first) else []\n",
    ),
    Mutation(
        "whole-group selection: the error names the file, not the directory around all, in a directory whose path pytest takes as no argument (open item 28)",
        "classify.py",
        "        argument, directory = _argument(path.name), f\" in the directory '{_from_run(config, path.parent)}'\"\n",
        "        argument, directory = _argument(above.path.name), f\" in the directory '{_from_run(config, path.parent)}'\"\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory of the file, not that of the directory around all, where pytest takes no path of it as an argument (open item 28)",
        "classify.py",
        "        argument, directory = _argument(path.name), f\" in the directory '{_from_run(config, path.parent)}'\"\n",
        "        argument, directory = _argument(path.name), f\" in the directory '{_from_run(config, above.path.parent)}'\"\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a file that a hook gives in the report of a directory above its own, whose report comes last (open item 28)",
        "plugin.py",
        "            elsewhere |= not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))\n",
        "            elsewhere = not found and (whole or _file(first) == _file(holder) and path.is_relative_to(lister.path))\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of a module in which a hook adds the file of the group in a collector, as if it were a directory (open item 28)",
        "plugin.py",
        "            lister = self._lister(first)\n",
        "            lister = self._last[self.place(first)[:-1]]\n",
    ),
    Mutation(
        "whole-group selection: the error names the file alone for a class that pytest finds by its names, as if the group were in the report of a directory with the path of the file (open item 28)",
        "plugin.py",
        "            first = [node, *self._way(node)][-1]\n",
        "            first = node\n",
    ),
    Mutation(
        "whole-group selection: the error names the path of the file, by which pytest does not find the group, once a hook has added a test of it (open item 28)",
        "plugin.py",
        "            if lister is None:  # a hook added it, or one around it\n"
        "                continue\n",
        "            if lister is None:  # a hook added it, or one around it\n"
        "                return None\n",
    ),
    Mutation(
        "whole-group selection: the error names the directory above the one for which a plugin has a collector that is no pytest.Directory (open item 28)",
        "plugin.py",
        "            directories.append(lister.path)\n",
        "            directories.append(self.place(first)[0])\n",
    ),
    Mutation(
        "whole-group selection: the error names the describe block of the first test left out, not the module (open item 28)",
        "classify.py",
        '    collector = test.getparent(pytest.Class) if group.kind == "class" else _outermost(test, pytest.Module)\n',
        '    collector = test.getparent(pytest.Class if group.kind == "class" else pytest.Module)\n',
    ),
    Mutation(
        "whole-group selection: the error gives the file for a pytest.Module that a plugin makes in a file of its own (open item 28)",
        "classify.py",
        '    if group.kind == "module" and group.key == above.nodeid:\n',
        '    if group.kind == "module":\n',
    ),
    Mutation(
        "whole-group selection: the error says that other tests run as well for the modules that a plugin makes in a file of its own with the node id of the file, which are one group (open item 28)",
        "classify.py",
        '    if group.kind == "module" and group.key == above.nodeid:\n'
        "        nodes = [above]  # every module to which a plugin gives the node id of the file is in one group, which the path alone runs\n",
        "",
    ),
    Mutation(
        "whole-group selection: the error gives the path alone, as for the module, for a class to which a plugin gives the node id of its module (open item 28)",
        "classify.py",
        '    if group.kind == "module" and group.key == above.nodeid:\n',
        "    if group.key == above.nodeid:\n",
    ),
    Mutation(
        "whole-group selection: the error names a pytest.Module that a plugin makes in a file of its own by its own name alone, not by those of the collectors around it too (open item 28)",
        "classify.py",
        "'::'.join(parts)}{directory}",
        "'::'.join(parts if group.kind == 'class' else [argument, *parts[1:][-1:]])}{directory}",
    ),
    Mutation(
        "whole-group selection: the names of a class in the error begin below its module, not below the file (open item 28)",
        "classify.py",
        "    file = _first_file(node, collection)\n"
        "    if file is None:\n",
        "    file = node.getparent(pytest.Module) if isinstance(node, pytest.Class) else _first_file(node, collection)\n"
        "    if file is None:\n",
    ),
    Mutation(
        "whole-group selection: the names in the error begin below the outermost file, not below the one that the error names (open item 28)",
        "classify.py",
        "    file = _first_file(node, collection)\n",
        "    file = next((one for one in node.listchain() if isinstance(one, pytest.File)), None)\n",
    ),
    Mutation(
        "whole-group selection: the names in the error without those of a collector that is neither a class nor a file (open item 28)",
        "classify.py",
        "    return None if None in names else names\n",
        "    return None if None in names else [name for name, one in zip(names, chain) if isinstance(one, (pytest.File, pytest.Class))]\n",
    ),
    Mutation(
        "whole-group selection: the names in the error compared in any order, so that a class with one of its name and node id deeper in the file is named (open item 28)",
        "classify.py",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes)\n",
        "    found = names is not None and all(set(names) <= set(_names(node, collection) or [None]) for node in nodes)\n",
    ),
    Mutation(
        "whole-group selection: the error gives the names of a class after the path of a directory, after which pytest takes none, where a plugin makes the class with no file above it (open item 28)",
        "classify.py",
        "    if file is None:\n"
        "        return None\n",
        "    if file is None:\n"
        "        return [node.name] if collection.name(node) else None\n",
    ),
    Mutation(
        "whole-group selection: a class in the error named by its __name__, not as pytest names it (open item 28)",
        "classify.py",
        "    return None if None in names else names\n",
        '    return None if None in names else [getattr(getattr(one, "obj", None), "__name__", name) if isinstance(one, pytest.Class) else name for name, one in zip(names, chain)]\n',
    ),
    Mutation(
        "whole-group selection: what stands after the path in the error cut from the node id of the group, not made from the names of the collectors (open item 28)",
        "classify.py",
        "    parts = [argument, *(names or [])]\n",
        '    names = [name for name in group.key.removeprefix(above.nodeid).split("::") if name] if names else []\n'
        "    parts = [argument, *(names or [])]\n",
    ),
    Mutation(
        "whole-group selection: the error gives a class whose name or whose outer class's name has '::', which pytest does not find (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or _cut(plain := [part.replace("::", "..") for part in parts]) != plain:',
    ),
    Mutation(
        "whole-group selection: a '::' in the names after the path in the error looked for in all but the last (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or _cut(plain := [*parts[:-1], parts[-1].replace("::", "..")]) != plain:',
    ),
    Mutation(
        "whole-group selection: the error gives a class whose outer class's name has '[', which pytest does not find (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or _cut(plain := [part.partition("[")[0] for part in parts]) != plain:',
    ),
    Mutation(
        "whole-group selection: a '[' looked for in the last of the names after the path in the error as well, where pytest takes it (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or _cut(parts) != parts or any("[" in part for part in parts):',
    ),
    Mutation(
        "whole-group selection: a '::' looked for after the '[' of the last of the names after the path in the error as well, where pytest takes it (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or _cut(parts) != parts or any("::" in part for part in parts):',
    ),
    Mutation(
        "whole-group selection: the names after the path in the error looked at one by one, not joined as pytest cuts them, so that a ':' at the end of one is missed (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or any("::" in part.partition("[")[0] for part in parts) or any("[" in part for part in parts[:-1]):',
    ),
    Mutation(
        "whole-group selection: the names after the path in the error looked at without the path, so that a ':' at the end of the path is missed (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        "not found or (parts[1:] and _cut(parts[1:]) != parts[1:]):",
    ),
    Mutation(
        "whole-group selection: the argument in the error cut up to its last '[', not up to its first (open item 28)",
        "classify.py",
        '    before, bracket, after = "::".join(parts).partition("[")\n',
        '    before, bracket, after = "::".join(parts).rpartition("[") if "[" in "::".join(parts) else ("::".join(parts), "", "")\n',
    ),
    Mutation(
        "whole-group selection: a '::' or a '[' looked for in the last two of the names after the path in the error only (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        "not found or _cut(last := [argument, *parts[1:][-2:]]) != last:",
    ),
    Mutation(
        "whole-group selection: a '::' or a '[' looked for in the names of classes only (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        "not found or _cut(classes := [argument, *(node.name for node in nodes[0].listchain() if isinstance(node, pytest.Class))]) != classes:",
    ),
    Mutation(
        "whole-group selection: the names after the path in the error looked at for a class only, not for a pytest.Module that a plugin makes in a file of its own (open item 28)",
        "classify.py",
        "not found or _cut(parts) != parts:",
        'not found or (group.kind == "class" and _cut(parts) != parts):',
    ),
    Mutation(
        "whole-group selection: the error does not say that the other tests of the file run as well, where pytest does not find the names (open item 28)",
        "classify.py",
        "        return f\"pytest {argument or '.'}{directory}, which runs the other tests there as well{note}\"\n",
        "        others = ', which runs the other tests there as well' if argument is None else ''\n"
        "        return f\"pytest {argument or '.'}{directory}{others}{note}\"\n",
    ),
    Mutation(
        "whole-group selection: the error names a class that no report lists, which pytest does not find (open item 28)",
        "classify.py",
        "    return None if None in names else names\n",
        "    return [name or one.name for name, one in zip(names, chain)]\n",
    ),
    Mutation(
        "whole-group selection: a collector that no report lists, which pytest does not find, looked for in the class only, not around it (open item 28)",
        "classify.py",
        "    return None if None in names else names\n",
        "    return None if None in names[-1:] else [name or one.name for name, one in zip(names, chain)]\n",
    ),
    Mutation(
        "whole-group selection: a class in the error named as it is named at the end of the collection, where a plugin can have given it another name than that by which pytest finds it (open item 28)",
        "plugin.py",
        "        return self._names[place] if self._way(node) and place[:-1] == self.place(node.parent) else None\n",
        "        return node.name if self._way(node) and place[:-1] == self.place(node.parent) else None\n",
    ),
    Mutation(
        "whole-group selection: the error names a class beside which a hook gives a test, which pytest does not run by that name (open item 28)",
        "classify.py",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes)\n",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes if isinstance(node, pytest.Collector))\n",
    ),
    Mutation(
        "whole-group selection: the error names one of two classes with one node id and two names, which pytest runs without the other (open item 28)",
        "classify.py",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes)\n",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes if isinstance(node, pytest.Item))\n",
    ),
    Mutation(
        "whole-group selection: the error names one of two modules with one node id and two names in a file of a plugin, which pytest runs without the other (open item 28)",
        "classify.py",
        "    names = None if elsewhere else _names(nodes[0], collection)\n",
        '    if group.kind == "module" and group.key != above.nodeid:\n'
        "        nodes = [collector]\n"
        "    names = None if elsewhere else _names(nodes[0], collection)\n",
    ),
    Mutation(
        "whole-group selection: the error names a class that a hook gives in the report of another collector than the one around it, which pytest does not find (open item 28)",
        "plugin.py",
        "        return self._names[place] if self._way(node) and place[:-1] == self.place(node.parent) else None\n",
        "        return self._names[place] if self._way(node) else None\n",
    ),
    Mutation(
        "whole-group selection: the class of a module that pytest collects twice taken for one that pytest does not find, so that the error does not name it (open item 28)",
        "plugin.py",
        "        return self._names[place] if self._way(node) and place[:-1] == self.place(node.parent) else None\n",
        "        return self._names[place] if self._way(node) and node in self._children.get(id(node.parent), []) else None\n",
    ),
    Mutation(
        "whole-group selection: another object of a collector that a report lists taken for one that pytest does not find, so that the error gives the file alone (open item 28)",
        "plugin.py",
        "return self.listed(node) or self.place(node) in self._listed.get(node.nodeid, {})\n",
        "return self.listed(node)\n",
    ),
    Mutation(
        "whole-group selection: a test taken for a collector with its node id, so that every run of a class with the node id of a doctest is refused (open item 28)",
        "plugin.py",
        "            if isinstance(child, pytest.Collector):\n"
        "                self._listed.setdefault(child.nodeid, {})[place] = child\n",
        "            self._listed.setdefault(child.nodeid, {})[place] = child\n",
    ),
    Mutation(
        "whole-group selection: the error names the file around a module that a hook gives in the report of the directory, by which pytest does not find the module (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return self.listed(node)\n",
    ),
    Mutation(
        "whole-group selection: the error names a module itself, not the file around it, where a hook gives a collector in place of that file (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return any(one is file and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
    ),
    Mutation(
        "whole-group selection: the error names a file that pytest does not collect, where a hook gives a collector of it in the report of another file (open item 28)",
        "plugin.py",
        "        first = [way[-1] for way in map(self._way, self._like([node])) if way]\n",
        "        first = [one for way in map(self._way, self._like([node])) for one in way]\n",
    ),
    Mutation(
        "whole-group selection: the error names a module itself, not the file around it, where the module class of a project wraps the module (open item 28)",
        "plugin.py",
        "        first = [way[-1] for way in map(self._way, self._like([node])) if way]\n",
        "        first = [way[-1] for way in [self._way(node)] if way]\n",
    ),
    Mutation(
        "whole-group selection: the error names a module itself, not the file around it, where a hook gives the module another node id after all reports (open item 28)",
        "plugin.py",
        "        first = [way[-1] for way in map(self._way, self._like([node])) if way]\n",
        "        first = [way[-1] for way in map(self._way, self._known(node.nodeid)) if way]\n",
    ),
    Mutation(
        "whole-group selection: the error names the file in whose module a hook adds that of the group in a collector, by which pytest does not find it (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return any(one.path == file.path for one in first)\n",
    ),
    Mutation(
        "whole-group selection: the error names a file of a plugin that a hook adds and no plugin collects, as if pytest found by its path what is in it (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return any(one.path == file.path and (isinstance(one, pytest.File) or self._in_a_report(one)) for one in first)\n",
    ),
    Mutation(
        "whole-group selection: the error names a file that a hook adds with a module class of its own, as if pytest made that one of the path (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return any(one.path == file.path and (isinstance(one, pytest.Module) or self._in_a_report(one)) for one in first)\n",
    ),
    Mutation(
        "whole-group selection: the error names a file of a plugin itself, by whose path pytest does not find it, where two files include it (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return bool(first) and all(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
    ),
    Mutation(
        "whole-group selection: the error names a file of a plugin itself, by whose path pytest does not find it, where two files include it and the first is in the run as a whole (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first[:1])\n",
    ),
    Mutation(
        "whole-group selection: the error names a file itself, not the module that includes it, where a hook adds that module, which pytest finds by its path (open item 28)",
        "plugin.py",
        "        return any(one.path == file.path and (type(one) is pytest.Module or self._in_a_report(one)) for one in first)\n",
        "        return any(one.path == file.path and self._in_a_report(one) for one in first)\n",
    ),
    Mutation(
        "whole-group selection: the error names a copy itself, not the file of a plugin around the file that includes it (open item 28)",
        "plugin.py",
        "        first = [way[-1] for way in map(self._way, self._like([node])) if way]\n",
        "        first = [way[0] for way in map(self._way, self._like([node])) if way]\n",
    ),
    Mutation(
        "whole-group selection: the error names a file itself, not the one that includes it, in a directory with a collector of a plugin that is no pytest.Directory (open item 28)",
        "plugin.py",
        "        while lister is not None and not _of_directory(lister) and id(lister) not in way:\n",
        "        while not isinstance(lister, (pytest.Session, pytest.Directory, type(None))) and id(lister) not in way:\n",
    ),
    Mutation(
        "whole-group selection: the error does not say that the other tests run as well where pytest finds nothing of the group by its names (open item 28)",
        "classify.py",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes)\n",
        "    found = all((_names(node, collection) or [])[: len(names or [])] == (names or []) for node in nodes)\n",
    ),
    Mutation(
        "whole-group selection: the error does not name a module of a plugin where a collector in it has its node id, though the names run both (open item 28)",
        "classify.py",
        "    found = names is not None and all((_names(node, collection) or [])[: len(names)] == names for node in nodes)\n",
        "    found = names is not None and all(_names(node, collection) == names for node in nodes)\n",
    ),
    Mutation(
        "whole-group selection: the names in the error those of the object of the class that the first test left out is in, which no report lists where a hook makes it for the test (open item 28)",
        "classify.py",
        "    names = None if elsewhere else _names(nodes[0], collection)\n",
        '    names = None if elsewhere else _names(collector if group.kind == "class" else nodes[0], collection)\n',
    ),
    Mutation(
        "whole-group selection: only the module collectors that ask are classified, not all those of the file",
        "classify.py",
        '                    tests += [("module", test) for test in _tests(node, key, _in_module, collection)]\n',
        "                    if _module_asks(key, node, collection):\n"
        '                        tests += [("module", test) for test in _tests(node, key, _in_module, collection)]\n',
    ),
    Mutation(
        "whole-group selection: the module collectors of a file are checked only if all of them ask",
        "classify.py",
        '            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in known):\n',
        "            if all(_module_asks(key, node, collection) for node in known):\n",
    ),
    Mutation(
        "whole-group selection: only the tests of the last module that is checked are looked at",
        "classify.py",
        "                for node in collection.of_module(modules):\n"
        '                    tests += [("module", test) for test in _tests(node, key, _in_module, collection)]\n',
        '                tests = [("module", test) for node in collection.of_module(modules) for test in _tests(node, key, _in_module, collection)]\n',
    ),
    Mutation(
        "whole-group selection: of the module collectors of the selected tests of a group only the first searched for the tests left out (open item 28)",
        "classify.py",
        "                for node in collection.of_module(modules):\n",
        "                for node in collection.of_module(modules[:1]):\n",
    ),
    Mutation(
        "whole-group selection: of the module collectors of the selected tests of a group only the last searched for the tests left out (open item 28)",
        "classify.py",
        "                for node in collection.of_module(modules):\n",
        "                for node in collection.of_module(modules[-1:]):\n",
    ),
    Mutation(
        "whole-group selection: a module checked as soon as it has any selected test",
        "classify.py",
        "        if group.kind in in_groups:\n"
        "            in_groups[group.kind].setdefault(group.key, []).append(item)\n",
        "        if group.kind in in_groups:\n"
        "            in_groups[group.kind].setdefault(group.key, []).append(item)\n"
        "        if (module := _outermost(item, pytest.Module)) is not None:\n"
        '            in_groups["module"].setdefault(module.nodeid, []).append(item)\n',
    ),
    Mutation(
        "whole-group selection: the class of a selected test of any kind of group is checked",
        "classify.py",
        "        if group.kind in in_groups:\n"
        "            in_groups[group.kind].setdefault(group.key, []).append(item)\n",
        "        if group.kind in in_groups:\n"
        "            in_groups[group.kind].setdefault(group.key, []).append(item)\n"
        "        if (cls := item.getparent(pytest.Class)) is not None:\n"
        '            in_groups["class"].setdefault(cls.nodeid, []).append(item)\n',
    ),
    Mutation(
        "whole-group selection: a class that has no report collected to find out whether it asks (open item 28)",
        "classify.py",
        "        elif collection.reported(node):\n",
        "        else:\n",
    ),
    Mutation(
        "whole-group selection: what a hook gives of a class in the report of another collector not read for what asks in the class (open item 28)",
        "classify.py",
        "        if not isinstance(node, pytest.Class):\n"
        "            nodes.append(node)\n"
        "        elif collection.reported(node):\n",
        "        if isinstance(node, pytest.Class) and collection.reported(node):\n",
    ),
    Mutation(
        "whole-group selection: a class that a hook makes for tests that it adds, with the name of one of the module, read for what asks from the selected ones only (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        "            listed = collection.of_class(classes) if any(collection.listed(cls) for cls in classes) else []\n"
        '            if ("class", key) in asking or _class_asks(key, listed, collection):\n',
    ),
    Mutation(
        "whole-group selection: the marker of a class that has no report asks beside those of its selected tests (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if any(_asks(cls, ("class",)) for cls in classes if not collection.reported(cls)) or ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
    ),
    Mutation(
        "whole-group selection: a module checked only if the last of its module collectors asks",
        "classify.py",
        '            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in known):\n',
        "            if any(_module_asks(key, node, collection) for node in collection.of_module(modules)[-1:]):\n",
    ),
    Mutation(
        "whole-group selection: a module checked only if one of its module collectors that hold a selected test asks, not where the functions ask and only a doctest is selected",
        "classify.py",
        '            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in known):\n',
        '            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in modules):\n',
    ),
    Mutation(
        "whole-group selection: the keyword in the pytestmark of a module asks for nothing where a hook gives only blocks of the module in its place (open item 28)",
        "classify.py",
        "            known = dict.fromkeys([*modules, *collection.of_module(modules)])\n",
        "            known = collection.of_module(modules)\n",
    ),
    Mutation(
        "whole-group selection: the keyword on a selected test of the module asks for nothing where the report of a collector in the module lists the test (open item 28)",
        "classify.py",
        '            if ("module", key) in asking or any(_module_asks(key, node, collection) for node in known):\n',
        "            if any(_module_asks(key, node, collection) for node in known):\n",
    ),
    Mutation(
        "whole-group selection: the keyword on a test that a hook adds in a module asks for nothing, since no report lists the test (open item 28)",
        "classify.py",
        "        asking = {(group.kind, group.key) for group, tests in whole_values.items() if True in tests}\n",
        "        asking = {\n"
        "            (group.kind, group.key)\n"
        "            for item, group in selected\n"
        '            if (group.kind == "class" or collection.listed(item)) and _whole(item, group.kind) is True\n'
        "        }\n",
    ),
    Mutation(
        "whole-group selection: the keyword that a plugin puts on the collector of a module asks for nothing where the run does not collect the module (open item 28)",
        "classify.py",
        "            known = dict.fromkeys([*modules, *collection.of_module(modules)])\n",
        "            known = [one for one in collection.of_module(modules) if _child(key, one) is not None or collection.reported(one)]\n"
        "            known = dict.fromkeys([*modules, *known])\n",
    ),
    Mutation(
        "whole-group selection: of the modules of the selected tests of a group only that of the first looked at (open item 28)",
        "classify.py",
        "        modules = list(dict.fromkeys(_outermost(item, pytest.Module) for item in items))\n",
        "        modules = [_outermost(items[0], pytest.Module)]\n",
    ),
    Mutation(
        "whole-group selection: of the modules of the selected tests of a group only that of the last looked at (open item 28)",
        "classify.py",
        "        modules = list(dict.fromkeys(_outermost(item, pytest.Module) for item in items))\n",
        "        modules = [_outermost(items[-1], pytest.Module)]\n",
    ),
    Mutation(
        "whole-group selection: of the classes of the selected tests of a group only that of the first asked for the keyword (open item 28)",
        "classify.py",
        "_class_asks(key, collection.of_class(classes), collection)",
        "_class_asks(key, collection.of_class(classes[:1]), collection)",
    ),
    Mutation(
        "whole-group selection: a group by module looked for in the nearest pytest.Module of its tests, as a block of pytest-describe, not in the outermost (open item 28)",
        "classify.py",
        "            modules = list(dict.fromkeys(_outermost(item, pytest.Module) for item in items))\n",
        "            modules = list(dict.fromkeys(item.getparent(pytest.Module) for item in items))\n",
    ),
    Mutation(
        "whole-group selection: the tests after another object of a selected test missed (open item 28)",
        "classify.py",
        "        if place in places:\n"
        "            continue\n",
        "        if place in places:\n"
        "            break\n",
    ),
    Mutation(
        "whole-group selection: a test that is left out taken for one of the group of a selected test with its node id (open item 28)",
        "classify.py",
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n",
        "            group = groups.get(item.nodeid) or Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n",
    ),
    Mutation(
        "whole-group selection: a class that has no report asks for nothing (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        "            if _class_asks(key, collection.of_class(classes), collection):\n",
    ),
    Mutation(
        "whole-group selection: a class that has no report read for what asks from the first of its selected tests only (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if _asks(items[0], ("class",)) or _class_asks(key, collection.of_class(classes), collection):\n',
    ),
    Mutation(
        "whole-group selection: a class that has no report read for what asks from the last of its selected tests only (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if _asks(items[-1], ("class",)) or _class_asks(key, collection.of_class(classes), collection):\n',
    ),
    Mutation(
        "whole-group selection: a class that has no report read for what asks from its own marker, not from those of its tests (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if any(_asks(cls, ("class",)) for cls in classes) or _class_asks(key, collection.of_class(classes), collection):\n',
    ),
    Mutation(
        "whole-group selection: a class that has no report read for what asks from every selected test of the run (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        '            if any(kind == "class" for kind, _ in asking) or _class_asks(key, collection.of_class(classes), collection):\n',
    ),
    Mutation(
        "whole-group selection: the collectors around a class collected to find out whether it asks (open item 28)",
        "classify.py",
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
        "            collection.collect_around(classes)\n"
        '            if ("class", key) in asking or _class_asks(key, collection.of_class(classes), collection):\n',
    ),
    Mutation(
        "whole-group selection: the class of a selected test checked when a test of a nested class asks",
        "classify.py",
        "            nodes += [child for child in collection.children(node) if _in_class(child, key)]\n",
        "            nodes += _tests(node, key, lambda child, key: True, collection)\n",
    ),
    Mutation(
        "whole-group selection: no_partial_selection=False written out counts as True",
        "classify.py",
        "    return whole\n",
        "    return True\n",
    ),
    Mutation(
        "whole-group selection: a group without a selected test counts as one that allows no partial selection",
        "classify.py",
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n",
        "    wholes = frozenset(group for group, values in whole_values.items() if True in values)\n",
    ),
    Mutation(
        "whole-group selection: the disagreement on no_partial_selection checked after the partial selection (decision 23)",
        "classify.py",
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n",
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n",
    ),
    Mutation(
        "whole-group selection: the errors of the own markers of the tests that are not selected reported after a partial selection (decision 23)",
        "classify.py",
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n",
        "            try:\n"
        "                group = Group(_wave(item, waves, default), *_group(item))\n"
        "            except pytest.UsageError as error:\n"
        "                left_out.setdefault(None, {}).setdefault('', error)\n"
        "                continue\n"
        "            try:\n"
        "                _stops(item)\n"
        "                whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            except pytest.UsageError as error:\n"
        "                left_out.setdefault(None, {}).setdefault('', error)\n"
        "            if group.kind == kind:  # its own group is read as well, but not in each copy of its file (_Collection._with_given)\n"
        "                left_out.setdefault(group, {}).setdefault(item.nodeid, item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for _, group in selected if True in whole_values[group])\n"
        "    for group, others in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, list(others.values()), collection))\n"
        "    if None in left_out:\n"
        "        raise left_out[None]['']\n",
    ),
    Mutation(
        "whole-group selection: the tests below a collector listed with its own tests first, not in the order of the collection",
        "classify.py",
        "    tests = []\n"
        "    for child in children:\n",
        "    tests = []\n"
        "    for child in sorted(children, key=lambda child: not isinstance(child, pytest.Item)):\n",
    ),
    Mutation(
        "whole-group selection: only modules and classes inside a module searched for the tests of its group",
        "classify.py",
        "            tests += _tests(child, key, inside, collection, read)\n",
        "            if isinstance(child, (pytest.Item, pytest.Module, pytest.Class)):\n"
        "                tests += _tests(child, key, inside, collection, read)\n",
    ),
    Mutation(
        "whole-group selection: the error names the first five tests left out by node id, not in the order of the collection",
        "classify.py",
        '    names = ", ".join(test.nodeid for test in tests[:5])\n',
        '    names = ", ".join(sorted(test.nodeid for test in tests)[:5])\n',
    ),
    Mutation(
        "whole-group selection: exactly five tests left out get 'and 0 other'",
        "classify.py",
        "    if len(tests) > 5:\n",
        "    if len(tests) >= 5:\n",
    ),
    Mutation(
        "whole-group selection: one other test left out is called 'others'",
        "classify.py",
        "other{'s' if others > 1 else ''}",
        "others",
    ),
    Mutation(
        "whole-group selection and files with one node id: a path in the error relative to the current directory at the end of collection",
        "classify.py",
        "        relative = os.path.relpath(path, config.invocation_params.dir)\n",
        "        relative = os.path.relpath(path)\n",
    ),
    Mutation(
        "whole-group selection: the error says how to run a nested class by its last name only",
        "classify.py",
        "'::'.join(parts)",
        "'::'.join([argument, *parts[1:][-1:]])",
    ),
    Mutation(
        "whole-group selection: the error gives the node id of a class from the root directory, not from the directory of the run",
        "classify.py",
        "'::'.join(parts)",
        "group.key if group.kind == 'class' and not directory else '::'.join(parts)",
    ),
    Mutation(
        "whole-group selection: the error says how to run the module for a group by class",
        "classify.py",
        "'::'.join(parts)",
        "'::'.join(parts if directory or group.kind != 'class' else [argument])",
    ),
    Mutation(
        "whole-group selection: the error gives a path with '[', which pytest takes as no argument (open item 28)",
        "classify.py",
        '    if "[" in path or "::" in path:\n',
        '    if "::" in path:\n',
    ),
    Mutation(
        "whole-group selection: the error gives a path with '::', which pytest takes as no argument (open item 28)",
        "classify.py",
        '    if "[" in path or "::" in path:\n',
        '    if "[" in path:\n',
    ),
    Mutation(
        "whole-group selection: '[' and '::' looked for in the last two parts of the path in the error only (open item 28)",
        "classify.py",
        '    if "[" in path or "::" in path:\n        return None\n',
        '    if any("[" in part or "::" in part for part in path.split("/")[-2:]):\n'
        "        return None\n",
    ),
    Mutation(
        "whole-group selection: a path with one ':' taken for one that pytest does not take (open item 28)",
        "classify.py",
        '    if "[" in path or "::" in path:\n        return None\n',
        '    if "[" in path or ":" in path:\n        return None\n',
    ),
    Mutation(
        "whole-group selection: a path with a ']' taken for one that pytest does not take (open item 28)",
        "classify.py",
        '    if "[" in path or "::" in path:\n        return None\n',
        '    if "]" in path or "[" in path or "::" in path:\n        return None\n',
    ),
    Mutation(
        "whole-group selection: the error gives the name of a file with '[' or '::' in it, in the directory of the file (open item 28)",
        "classify.py",
        "_argument(path.name), ",
        "path.name, ",
    ),
    Mutation(
        "whole-group selection: the error gives a path that begins with '-' as it is, which pytest reads as options (open item 28)",
        "classify.py",
        'path.startswith(("-", "@"))',
        'path.startswith("@")',
    ),
    Mutation(
        "whole-group selection: the error gives a path that begins with '@' as it is, which pytest reads as a file of arguments (open item 28)",
        "classify.py",
        'path.startswith(("-", "@"))',
        'path.startswith("-")',
    ),
    Mutation(
        "whole-group selection: the error gives the name of a file that begins with '-' as it is, where the path has no directory (open item 28)",
        "classify.py",
        'path.startswith(("-", "@"))',
        'path.startswith("@") or (path.startswith("-") and "/" in path)',
    ),
    Mutation(
        "whole-group selection: the error gives a path that begins with '-' or '@' as it is for a group by class (open item 28)",
        "classify.py",
        "'::'.join(parts)",
        "'::'.join([argument.removeprefix('./'), *parts[1:]] if parts[1:] else parts)",
    ),
    Mutation(
        "whole-group selection: whether pytest takes the path in the error judged from the root directory, not from the directory of the run (open item 28)",
        "classify.py",
        "    if argument is None:\n",
        "    if argument is None or _argument(os.path.relpath(above.path, config.rootpath)) is None:\n",
    ),
    Mutation(
        "whole-group selection: the directory for the command in the error given from the root directory, not from the directory of the run (open item 28)",
        "classify.py",
        "{_from_run(config, path.parent)}",
        "{os.path.relpath(path.parent, config.rootpath)}",
    ),
    Mutation(
        "whole-group selection: the directory for the command in the error is empty for a file in the directory of the run (open item 28)",
        "classify.py",
        "{_from_run(config, path.parent)}",
        "{os.path.dirname(_from_run(config, path))}",
    ),
    Mutation(
        "whole-group selection: the error gives the module for a group by class where the command is for another directory (open item 28)",
        "classify.py",
        "'::'.join(parts)",
        "'::'.join([argument] if directory and group.kind == 'class' else parts)",
    ),
    Mutation(
        "whole-group selection: the error names a nested class by its last name only where the command is for another directory (open item 28)",
        "classify.py",
        "'::'.join(parts)",
        "'::'.join([argument, *parts[1:][-1:]] if directory else parts)",
    ),
    # state.py
    Mutation(
        "only failures of the call count, not those of setup and teardown",
        "state.py",
        "    return report.failed\n",
        '    return report.failed and report.when == "call"\n',
    ),
    Mutation(
        "skips count as failures",
        "state.py",
        "    return report.failed\n",
        "    return report.failed or report.skipped\n",
    ),
    Mutation(
        "failed subtest does not count of itself, only through the report of its test (open item 28)",
        "state.py",
        "    return report.failed\n",
        '    return report.failed and not hasattr(report, "context")\n',
    ),
    Mutation(
        "failure of a test with an xfail marker never counts, also when the test is reported as failed (strict, raises=, --runxfail)",
        "state.py",
        "    return report.failed\n",
        '    return report.failed and "xfail" not in getattr(report, "keywords", ())\n',
    ),
    Mutation(
        "error in the setup or teardown of a test with an xfail marker does not count",
        "state.py",
        "    return report.failed\n",
        '    return report.failed and not (report.when != "call" and "xfail" in getattr(report, "keywords", ()))\n',
    ),
    Mutation(
        "xfail test that passes counts as a failure",
        "state.py",
        "    return report.failed\n",
        '    return report.failed or (report.passed and hasattr(report, "wasxfail"))\n',
    ),
    Mutation(
        "blocked wave does not block the next",
        "state.py",
        "        if cause is not None:\n"
        "            return cause  # a blocked wave blocks the next one, for the same cause\n",
        "",
    ),
    Mutation(
        "error in a blocked wave takes over the cause of the block (failure of the previous wave looked at before its block)",
        "state.py",
        "        if cause is not None:\n"
        "            return cause  # a blocked wave blocks the next one, for the same cause\n"
        "        if self._failures.first(previous) is not None and previous not in self._continue_on_failure:\n"
        "            return previous\n"
        "        return None\n",
        "        if self._failures.first(previous) is not None and previous not in self._continue_on_failure:\n"
        "            return previous\n"
        "        return cause  # a blocked wave blocks the next one, for the same cause\n",
    ),
    Mutation(
        "block by a wave whose name is empty does not reach the waves after the next (cause tested for truth, not for None)",
        "state.py",
        "        if cause is not None:\n",
        "        if cause:\n",
    ),
    Mutation(
        "continue_on_failure ignored",
        "state.py",
        " and previous not in self._continue_on_failure",
        "",
    ),
    Mutation(
        "verdict not kept",
        "state.py",
        "        while len(self._verdicts) <= index:\n",
        "        self._verdicts = []\n        while len(self._verdicts) <= index:\n",
    ),
    Mutation(
        "failed waves shared between runs",
        "state.py",
        "        self._failed: dict[str | Group | int | None, dict[int, str]] = {}",
        "        self._failed = Failures.add.__dict__.setdefault('shared', {})",
    ),
    Mutation(
        "failure of an attempt that is run again counts, such as that of a subtest (open item 28)",
        "state.py",
        '        if report.outcome == "rerun":\n',
        "        if False:\n",
    ),
    Mutation(
        "rerun not heeded on the report of the setup (open item 28)",
        "state.py",
        '        if report.outcome == "rerun":\n',
        '        if report.outcome == "rerun" and report.when != "setup":\n',
    ),
    Mutation(
        "rerun not heeded on the report of the teardown (open item 28)",
        "state.py",
        '        if report.outcome == "rerun":\n',
        '        if report.outcome == "rerun" and report.when != "teardown":\n',
    ),
    Mutation(
        "failures of an attempt that is run again taken back for the first attempt of a test only (open item 28)",
        "state.py",
        '        if report.outcome == "rerun":\n',
        '        again = self.__dict__.setdefault("_again", set())\n'
        '        if report.outcome == "rerun" and report.nodeid in again:\n'
        "            since_start.clear()\n"
        '        elif report.outcome == "rerun":\n'
        "            again.update([report.nodeid] if since_start else [])\n",
    ),
    Mutation(
        "only the last failure of an attempt that is run again taken back (open item 28)",
        "state.py",
        "            for number, owners in since_start:\n",
        "            for number, owners in since_start[-1:]:\n",
    ),
    Mutation(
        "only the first failure of an attempt that is run again taken back (open item 28)",
        "state.py",
        "            for number, owners in since_start:\n",
        "            for number, owners in since_start[:1]:\n",
    ),
    Mutation(
        "failure of an attempt that is run again taken back only while it is the first of its wave (open item 28)",
        "state.py",
        "            for number, owners in since_start:\n",
        "            for number, owners in since_start:\n"
        "                if number != next(iter(self._failed[group.wave])):\n"
        "                    continue\n",
    ),
    Mutation(
        "failure of an attempt that is run again taken back only while it is the only one of its wave (open item 28)",
        "state.py",
        "            for number, owners in since_start:\n",
        "            for number, owners in since_start:\n"
        "                if len(self._failed[group.wave]) > 1:\n"
        "                    continue\n",
    ),
    Mutation(
        "failure of an attempt that is run again kept when another test has failed since (open item 28)",
        "state.py",
        "            for number, owners in since_start:\n",
        "            for number, owners in since_start if since_start and since_start[-1][0] == self._number else ():\n",
    ),
    Mutation(
        "failure that a plugin reruns counts, although the test passes on its rerun",
        "state.py",
        "            since_start.clear()\n        elif",
        "            since_start.clear()\n"
        "            for owner in (group.wave, group):\n"
        "                self._failed.setdefault(owner, {})[-1] = report.nodeid\n"
        "        elif",
    ),
    Mutation(
        "rerun takes back every failure of the wave and the group, also those of other tests (open item 28)",
        "state.py",
        "            for number, owners in since_start:\n"
        "                for owner in owners:\n"
        "                    del self._failed[owner][number]\n",
        "            for owner in (group.wave, group):\n"
        "                self._failed.get(owner, {}).clear()\n",
    ),
    Mutation(
        "failure that a rerun takes back stays one of the test itself, so that the stop of its group does not reach it (open item 28)",
        "state.py",
        "                for owner in owners:\n"
        "                    del self._failed[owner][number]\n",
        "                for owner in owners[:2]:\n"
        "                    del self._failed[owner][number]\n",
    ),
    Mutation(
        "rerun takes back every failure of the test itself, also that of an earlier attempt that counts (open item 28)",
        "state.py",
        "            since_start.clear()\n"
        "        elif",
        "            since_start.clear()\n"
        "            self._failed.pop(itself, None)\n"
        "        elif",
    ),
    Mutation(
        "start of a test forgets the failures of the attempts of other tests that are still running (open item 28)",
        "state.py",
        "        self._since_start[nodeid] = []\n",
        "        self._since_start = {nodeid: []}\n",
    ),
    Mutation(
        "failures of an attempt kept by the name of the test function, so the start of another test of that name forgets them (open item 28)",
        "state.py",
        "        self._since_start[nodeid] = []\n"
        "\n"
        "    def add(self, group: Group, test: str, report: pytest.TestReport, itself: int | None = None) -> None:\n"
        '        """Take a report of ``test``, a test of ``group``, for the group and for its wave.  The report can have another node id.\n'
        "\n"
        "        ``itself`` is the id() of the test where the report is of what it did itself.\n"
        '        """\n'
        "        since_start = self._since_start.setdefault(test, [])\n",
        '        self._since_start[nodeid.rpartition("::")[2]] = []\n'
        "\n"
        "    def add(self, group: Group, test: str, report: pytest.TestReport, itself: int | None = None) -> None:\n"
        '        """Take a report of ``test``, a test of ``group``, for the group and for its wave.  The report can have another node id.\n'
        "\n"
        "        ``itself`` is the id() of the test where the report is of what it did itself.\n"
        '        """\n'
        '        since_start = self._since_start.setdefault(test.rpartition("::")[2], [])\n',
    ),
    Mutation(
        "failures of an attempt kept by the file of the test, so the start of another test of the file forgets them (open item 28)",
        "state.py",
        "        self._since_start[nodeid] = []\n"
        "\n"
        "    def add(self, group: Group, test: str, report: pytest.TestReport, itself: int | None = None) -> None:\n"
        '        """Take a report of ``test``, a test of ``group``, for the group and for its wave.  The report can have another node id.\n'
        "\n"
        "        ``itself`` is the id() of the test where the report is of what it did itself.\n"
        '        """\n'
        "        since_start = self._since_start.setdefault(test, [])\n",
        '        self._since_start[nodeid.partition("::")[0]] = []\n'
        "\n"
        "    def add(self, group: Group, test: str, report: pytest.TestReport, itself: int | None = None) -> None:\n"
        '        """Take a report of ``test``, a test of ``group``, for the group and for its wave.  The report can have another node id.\n'
        "\n"
        "        ``itself`` is the id() of the test where the report is of what it did itself.\n"
        '        """\n'
        '        since_start = self._since_start.setdefault(test.partition("::")[0], [])\n',
    ),
    Mutation(
        "number of a failure that was taken back given again, so a later failure takes the place of another test's (open item 28)",
        "state.py",
        "            since_start.clear()\n",
        "            self._number -= len(since_start)\n            since_start.clear()\n",
    ),
    Mutation(
        "first failure of a group is that of the first test that ever failed, also when it passed on its rerun (open item 28)",
        "state.py",
        "                self._failed.setdefault(owner, {})[self._number] = test\n",
        '                ever = self.__dict__.setdefault("_ever", {}).setdefault(owner, test)\n'
        "                self._failed.setdefault(owner, {})[self._number] = ever\n",
    ),
    Mutation(
        "first failure of a wave and a group is that of the first failed test by name, not by the order of the reports",
        "state.py",
        "        return next(iter(self._failed.get(owner, {}).values()), None)\n",
        "        return min(self._failed.get(owner, {}).values(), default=None)\n",
    ),
    Mutation(
        "only the first failure of a wave and a group kept, so a rerun of its test hides a later one (open item 28)",
        "state.py",
        "                self._failed.setdefault(owner, {})[self._number] = test\n",
        "                self._failed.setdefault(owner, {})[self._number] = test\n"
        "                if len(self._failed[owner]) > 1:\n"
        "                    del self._failed[owner][self._number]\n",
    ),
    Mutation(
        "node ids that change: a failure kept under the node id of its report (open item 28)",
        "state.py",
        "[self._number] = test\n",
        "[self._number] = report.nodeid\n",
    ),
    Mutation(
        "node ids that change: the failures of an attempt kept under the node id of each report, so that a rerun does not take back all (open item 28)",
        "state.py",
        "self._since_start.setdefault(test, [])",
        "self._since_start.setdefault(report.nodeid, [])",
    ),
    # classify.py and plugin.py: files with one node id (open item 25)
    Mutation(
        "files with one node id: the check taken out",
        "classify.py",
        "        if paths.setdefault(file.nodeid, path) != path:\n",
        "        if False:\n",
    ),
    Mutation(
        "files with one node id: the node ids of the selected tests compared, not those of the files",
        "classify.py",
        "    for file in files:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n"
        "        if paths.setdefault(file.nodeid, path) != path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], path))\n",
        "    for file in items:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n"
        "        if paths.setdefault(file.nodeid, path) != path:\n"
        '            nodeid = file.nodeid.partition("::")[0]\n'
        "            raise pytest.UsageError(_one_node_id(config, nodeid, paths[file.nodeid], path))\n",
    ),
    Mutation(
        "files with one node id: only the files with a selected test counted",
        "classify.py",
        "    for file in files:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n",
        "    for file in [file for file in files if any(item.path == file.path for item in items)]:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n",
    ),
    Mutation(
        "files with one node id: the check made after the markers are classified",
        "classify.py",
        "    # Before any marker is classified: the markers of two files with one node id would be read as those of one.\n"
        "    paths: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n"
        "        if paths.setdefault(file.nodeid, path) != path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], path))\n"
        "\n"
        "    groups = {}\n",
        "    def late() -> None:\n"
        "        paths: dict[str, Path] = {}\n"
        "        for file in files:\n"
        "            path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n"
        "            if paths.setdefault(file.nodeid, path) != path:\n"
        "                raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], path))\n"
        "\n"
        "    classification = _classify(config, items, collection, waves, default, continue_on_failure)\n"
        "    late()\n"
        "    return classification\n"
        "\n"
        "\n"
        "def _classify(config, items, collection, waves, default, continue_on_failure):\n"
        "    groups = {}\n",
    ),
    Mutation(
        "files with one node id: the path not compared, so that one file collected twice is taken for two",
        "classify.py",
        "        if paths.setdefault(file.nodeid, path) != path:\n",
        "        if file.nodeid in paths or paths.setdefault(file.nodeid, path) != path:\n",
    ),
    Mutation(
        "files with one node id: a str that a hook gives a file as its path compared as it is, so that the file and the module of that path are taken for two (open item 28)",
        "classify.py",
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n",
        "        path = file.path\n",
    ),
    Mutation(
        "files with one node id: a relative path that a hook gives a file compared as it is, so that the file and the module of that path are taken for two (open item 28)",
        "classify.py",
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n",
        "        path = Path(file.path)\n",
    ),
    Mutation(
        "files with one node id: a file to which a hook gives a str as its path left out, so that it and another file with its node id are taken for one (open item 28)",
        "classify.py",
        "        if paths.setdefault(file.nodeid, path) != path:\n",
        "        if isinstance(file.path, Path) and paths.setdefault(file.nodeid, path) != path:\n",
    ),
    Mutation(
        "files with one node id: only module collectors compared, not the files of other plugins",
        "plugin.py",
        "        if isinstance(collector, pytest.File):\n            self._collection.files.append(collector)\n",
        "        if isinstance(collector, pytest.Module):\n            self._collection.files.append(collector)\n",
    ),
    Mutation(
        "files with one node id: a file that a plugin collects in another not counted",
        "plugin.py",
        "        if isinstance(collector, pytest.File):\n"
        "            self._collection.files.append(collector)\n",
        "        if isinstance(collector, pytest.File) and collector.parent.getparent(pytest.File) is None:\n"
        "            self._collection.files.append(collector)\n",
    ),
    Mutation(
        "files with one node id: the check made in a run that pytest-waves leaves alone",
        "classify.py",
        "    if not (waves or default or continue_on_failure or any(_has_marker(item) for item in items)):\n",
        "    seen: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        if seen.setdefault(file.nodeid, file.path) != file.path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, seen[file.nodeid], file.path))\n"
        "    if not (waves or default or continue_on_failure or any(_has_marker(item) for item in items)):\n",
    ),
    Mutation(
        "files with one node id: the check made only on a whole collection",
        "plugin.py",
        "classify(session.config, session.items, collection, self._collection.files)\n",
        "classify(session.config, session.items, collection, self._collection.files if collection is not None else ())\n",
    ),
    Mutation(
        "files with one node id: a file whose report has no children not counted",
        "plugin.py",
        "        if isinstance(collector, pytest.File):\n            self._collection.files.append(collector)\n",
        "        if isinstance(collector, pytest.File) and report.result:\n            self._collection.files.append(collector)\n",
    ),
    Mutation(
        "files with one node id: a file counted from the start of its collection, also one of which pytest makes no report (decision 1)",
        "plugin.py",
        "        self._collection.add(collector, [])\n",
        "        self._collection.add(collector, [])\n"
        "        if isinstance(collector, pytest.File):\n"
        "            self._collection.files.append(collector)\n",
    ),
    Mutation(
        "files with one node id: the check made only when a test is selected",
        "classify.py",
        "    for file in files:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n",
        "    for file in files if items else ():\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n",
    ),
    Mutation(
        "files with one node id: the check made after the selected tests are classified and agree on stop_on_failure",
        "classify.py",
        "    # Before any marker is classified: the markers of two files with one node id would be read as those of one.\n"
        "    paths: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n"
        "        if paths.setdefault(file.nodeid, path) != path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], path))\n"
        "\n"
        "    groups = {}\n"
        "    selected: list[tuple[pytest.Item, Group]] = []  # beside the groups, since two tests can have one node id\n"
        "    # For each group, the first selected test with each value of stop_on_failure, and the first\n"
        "    # classified test with each value of no_partial_selection, the selected tests first.\n"
        "    stop_values: dict[Group, dict[bool, str]] = {}\n"
        "    whole_values: dict[Group, dict[bool, str]] = {}\n"
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = Group(wave, *_group(item))\n"
        "        if groups.setdefault(item.nodeid, group) != group:\n"
        "            raise _two_groups(item.nodeid, groups[item.nodeid], group)\n"
        "        selected.append((item, group))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        '            raise _disagree(group, tests, "stop_on_failure")\n',
        "    groups = {}\n"
        "    selected: list[tuple[pytest.Item, Group]] = []  # beside the groups, since two tests can have one node id\n"
        "    # For each group, the first selected test with each value of stop_on_failure, and the first\n"
        "    # classified test with each value of no_partial_selection, the selected tests first.\n"
        "    stop_values: dict[Group, dict[bool, str]] = {}\n"
        "    whole_values: dict[Group, dict[bool, str]] = {}\n"
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = Group(wave, *_group(item))\n"
        "        if groups.setdefault(item.nodeid, group) != group:\n"
        "            raise _two_groups(item.nodeid, groups[item.nodeid], group)\n"
        "        selected.append((item, group))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        '            raise _disagree(group, tests, "stop_on_failure")\n'
        "    paths: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        path = Path(os.path.abspath(file.path))  # a hook can give a file a str, or a relative path\n"
        "        if paths.setdefault(file.nodeid, path) != path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], path))\n",
    ),
    Mutation(
        "tests with one node id: two in two groups no error, so that both count in the group of the first (open item 28)",
        "classify.py",
        "        if groups.setdefault(item.nodeid, group) != group:\n",
        "        if groups.setdefault(item.nodeid, group) is None:\n",
    ),
    Mutation(
        "two selected tests with one node id in two groups that differ by the key alone no error (open item 28)",
        "classify.py",
        "        if groups.setdefault(item.nodeid, group) != group:\n",
        '        if groups.setdefault(item.nodeid, group)._replace(key="") != group._replace(key=""):\n',
    ),
    Mutation(
        "two selected tests with one node id in two groups that differ by the kind alone no error (open item 28)",
        "classify.py",
        "        if groups.setdefault(item.nodeid, group) != group:\n",
        '        if groups.setdefault(item.nodeid, group)._replace(kind="") != group._replace(kind=""):\n',
    ),
    Mutation(
        "tests with one node id: two in two waves no error where the kind and the key of their groups are the same (open item 28)",
        "classify.py",
        "        if groups.setdefault(item.nodeid, group) != group:\n",
        "        if groups.setdefault(item.nodeid, group)[1:] != group[1:]:\n",
    ),
    Mutation(
        "tests with one node id: two in one group of one wave an error as well (open item 28)",
        "classify.py",
        "        if groups.setdefault(item.nodeid, group) != group:\n",
        "        if item.nodeid in groups or groups.setdefault(item.nodeid, group) != group:\n",
    ),
]


#: The workers of pytest-xdist over which a run of all tests spreads them.
#: --workers gives another number.
WORKERS = 4
#: What a run of all tests runs.
TESTS = (str(REPO / "tests"),)


class Run(NamedTuple):
    """What a run of pytest gave."""

    code: int
    #: The tests that failed, by their node ids, each once, in the order of pytest's summary.
    failed: list[str]
    output: str

    @property
    def passed(self) -> bool:
        return self.code == 0

    @property
    def tests_failed(self) -> bool:
        """Whether the run gave a test result, and tests failed."""
        return self.code == 1 and bool(self.failed)


class Judgement(NamedTuple):
    """The verdict on an entry, with what the check prints of it."""

    verdict: str
    detail: str
    #: The tests on which a kill rests.
    failed: Sequence[str] = ()
    #: The end of the output of a run that gave no test result.
    output: str = ""
    #: When no test of the first run failed again: those that failed there and in no second look.
    not_again: Sequence[str] | None = None


def main(argv: list[str]) -> int:
    try:
        workers, part, words = _arguments(argv[1:])
    except ValueError as error:
        print(error)
        return 1
    selected = [mutation for mutation in MUTATIONS if not words or any(word in mutation.name for word in words)]
    if not selected:
        print("no entry has one of these words in its name")
        return 1
    if part is not None:
        start, end = _bounds(len(selected), *part)
        if start == end:
            print(f"part {part[0]}/{part[1]} of the {len(selected)} selected entries is empty: choose fewer parts")
            return 1
        print(f"part {part[0]}/{part[1]}: entries {start + 1} to {end} of the {len(selected)} selected", flush=True)
        selected = selected[start:end]
    counts = {"killed": 0, "SURVIVED": 0, "STALE": 0, "BROKEN": 0}

    with tempfile.TemporaryDirectory() as tmp:
        control = _copy(Path(tmp) / "control")
        if not _is_used(control):
            print("the tests would not run against the copy of src/: PYTHONPATH does not come first here")
            return 1
        used, output = _what_workers_import(control, workers)
        if not used:
            print("the tests would not run against the copy of src/: the workers of a run with -n do not all import it")
            print(output[-3000:])
            return 1
        run = _run_tests(control, workers)
        if not run.passed:
            print(f"{'FAILED':9} control (no change): the tests do not pass as they are")
            print(run.output[-3000:])
            return 1
        print(f"{'ok':9} control (no change): {_passed(run.output)} tests passed", flush=True)

        for number, mutation in enumerate(selected):
            source = _copy(Path(tmp) / str(number))
            module = source / "pytest_waves" / mutation.file
            text = module.read_text(encoding="utf-8")
            if text.count(mutation.old) != 1:
                found = Judgement("STALE", f"the text stands {text.count(mutation.old)} times in {mutation.file}")
            else:
                module.write_text(text.replace(mutation.old, mutation.new), encoding="utf-8")
                found = _judge(source, workers)
            counts[found.verdict] += 1
            if found.not_again is not None:
                # Right before the line of the entry: tests/mutation_records.py reads what follows it as its failing tests.
                names = "; ".join(found.not_again) or "none"
                print(f"not again: {mutation.name}: failed with -n {workers} and in no second look: {names}")
            print(f"{found.verdict:9} {mutation.name}: {found.detail}")
            for nodeid in found.failed[:4]:
                print(" " * 12 + nodeid)
            if len(found.failed) > 4:
                print(" " * 12 + "...")
            if found.output:
                print(found.output[-3000:])
            sys.stdout.flush()
            shutil.rmtree(source)

    print(", ".join(f"{count} {verdict}" for verdict, count in counts.items()))
    return 0 if counts["killed"] == len(selected) else 1


def _judge(source: Path, workers: int) -> Judgement:
    """Run the tests against the changed copy in ``source``, look at a kill a second time, and give the verdict."""
    first = _run_tests(source, workers)
    if first.passed:
        return Judgement("SURVIVED", "all tests passed")
    if not first.tests_failed:
        return _broken(first)
    look = _look_again(source, first)
    if look.tests_failed:
        return _killed(look)
    # None of the tests fails alone.  All of them run once more, without the workers beside which they failed.
    whole = _run_tests(source, workers=0)
    if whole.passed:
        return Judgement("SURVIVED", "all tests passed", not_again=first.failed)
    if not whole.tests_failed:
        return _broken(whole)._replace(not_again=first.failed)
    look = _look_again(source, whole)
    if look.tests_failed:
        return _killed(look)._replace(not_again=[nodeid for nodeid in first.failed if nodeid not in look.failed])
    if not look.passed:
        return _broken(look)._replace(not_again=first.failed)
    return Judgement("SURVIVED", "all tests passed", not_again=first.failed)


def _killed(run: Run) -> Judgement:
    return Judgement("killed", f"tests failed: {len(run.failed)}", run.failed)


def _broken(run: Run) -> Judgement:
    return Judgement("BROKEN", f"pytest ended with exit code {run.code} and no test result", output=run.output)


def _arguments(arguments: list[str]) -> tuple[int, tuple[int, int] | None, list[str]]:
    """The workers of ``--workers N``, the part that ``--part K/N`` asks for, if any, and the words.

    Anything else is a word, so that a word such as ``--no-waves`` still selects its entry.
    """
    workers, part, words = WORKERS, None, []
    rest = iter(arguments)
    for argument in rest:
        if argument == "--workers":
            value = next(rest, "")
            if re.fullmatch(r"[1-9]\d*", value) is None:
                raise ValueError(f"--workers takes a number from 1 on, not {value!r}")
            workers = int(value)
            continue
        if argument != "--part":
            words.append(argument)
            continue
        value = next(rest, "")
        found = re.fullmatch(r"(\d+)/(\d+)", value)
        if found is None or not 1 <= int(found[1]) <= int(found[2]):
            raise ValueError(f"--part takes K/N with 1 <= K <= N, not {value!r}")
        part = int(found[1]), int(found[2])
    return workers, part, words


def _bounds(count: int, part: int, parts: int) -> tuple[int, int]:
    """Where part ``part`` of ``parts`` begins and ends among ``count`` entries: counted from 0, the end left out."""
    return (part - 1) * count // parts, part * count // parts


def _copy(target: Path) -> Path:
    """Copy src/ to ``target``."""
    shutil.copytree(REPO / "src", target, ignore=shutil.ignore_patterns("*.egg-info", "__pycache__"))
    return target


def _environment(source: Path) -> dict[str, str]:
    """The environment in which Python imports the package from ``source``.

    Temporary files go into a directory beside the copies.
    """
    path = os.pathsep.join(filter(None, [str(source), os.environ.get("PYTHONPATH")]))
    temporary = source.parent / "tmp"
    temporary.mkdir(exist_ok=True)
    return {
        **os.environ,
        "PYTHONPATH": path,
        "PYTHONDONTWRITEBYTECODE": "1",
        **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(temporary)),
    }


def _is_used(source: Path) -> bool:
    """Whether Python imports the package from ``source`` and not from where it is installed."""
    done = subprocess.run(
        [sys.executable, "-c", "import pytest_waves.plugin as module; print(module.__file__)"],
        env=_environment(source), capture_output=True, text=True,
    )
    return done.returncode == 0 and _is_below(done.stdout, source)


#: A plugin for a run of the tests: each worker writes down where it imported the package from.
PROBE = """
import pathlib

import pytest_waves.plugin


def pytest_configure(config):
    if hasattr(config, "workerinput"):
        note = pathlib.Path(__file__).with_name(config.workerinput["workerid"])
        note.write_text(pytest_waves.plugin.__file__, encoding="utf-8")
"""


def _what_workers_import(source: Path, workers: int) -> tuple[bool, str]:
    """Whether every worker of a run of the tests imports the package from ``source``, and what the run showed.

    The run is one of all tests as _run_tests makes it, with the plugin PROBE and a word that selects no test.
    """
    directory = source.parent / "probe"
    directory.mkdir()
    (directory / "mutation_check_probe.py").write_text(PROBE, encoding="utf-8")
    environment = _environment(source)
    environment["PYTHONPATH"] += os.pathsep + str(directory)
    done = subprocess.run(
        [*_pytest(workers), "-p", "mutation_check_probe", "-k", "no_test_has_this_in_its_name", *TESTS],
        cwd=REPO, env=environment, capture_output=True, text=True,
    )
    files = {note.name: note.read_text(encoding="utf-8") for note in sorted(directory.glob("gw*"))}
    used = len(files) == workers and all(_is_below(file, source) for file in files.values())
    imports = "".join(f"{worker} imported {file}\n" for worker, file in files.items())
    return used, done.stdout + done.stderr + imports


def _is_below(file: str, source: Path) -> bool:
    return source.resolve() in Path(file.strip()).resolve().parents


def _pytest(workers: int) -> list[str]:
    """The command of a run of the tests: with ``workers`` workers of pytest-xdist, or with 0 in one process."""
    command = [sys.executable, "-m", "pytest", "--no-waves", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE"]
    return command + (["-n", str(workers)] if workers else [])


def _run_tests(source: Path, workers: int) -> Run:
    """Run all tests against the package in ``source``."""
    return _run([*_pytest(workers), *TESTS], source)


def _look_again(source: Path, run: Run) -> Run:
    """Run the tests that failed in ``run`` once more against the package in ``source``, alone and in one process."""
    return _run([*_pytest(0), *run.failed], source)


def _run(command: list[str], source: Path) -> Run:
    done = subprocess.run(command, cwd=REPO, env=_environment(source), capture_output=True, text=True)
    failed = re.findall(r"^(?:FAILED|ERROR) (.+?)(?: - .*)?$", done.stdout, flags=re.M)
    return Run(done.returncode, list(dict.fromkeys(failed)), done.stdout + done.stderr)


def _passed(output: str) -> str:
    found = re.search(r"(\d+) passed", output)
    return found.group(1) if found else "?"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
