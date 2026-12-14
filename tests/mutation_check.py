#!/usr/bin/env python3
"""Mutation check: do the tests notice when the implementation breaks a rule?

Usage
    python tests/mutation_check.py [--part K/N] [WORD ...]

Every entry of MUTATIONS is one small change to the implementation that breaks
one rule of pytest-waves.  For each entry the script copies src/ to a temporary
directory, makes the change in the copy and runs the tests against the copy.
The tests have to fail then.  Nothing in the repository is changed.  The runs
keep their temporary files in that directory as well, so whatever a change
makes the plugin leave behind goes away with the copies.

The first run is the control: the copy without a change, which has to pass.
When words are given, only the entries with one of the words in their name
are run after it.

With --part K/N, only part K of N of these entries is run, after its own
control run: of the n entries that the words select (the whole list without
words), those at positions (K-1)*n//N to K*n//N - 1, counted from 0, in list
order.  So the N parts of one split hold every entry exactly once.  Choose N
so that a part ends within the time limit of the environment.

A verdict belongs to an entry, not to a part.  A full check has passed for a
commit when every entry of the list has the verdict "killed" and that verdict
holds on the commit: it was got there, or on an earlier commit since which
neither the code nor the entry nor the tests that failed under it have
changed.  An entry that is not killed, and the entries without a line of a
part that was cut off, run again by name.  Section 6 of
docs/design/pytest-waves-architecture-plan.md has the rule in full and the
procedure of a full check: what to look at before and after each part, and
when a line does not count.  tests/mutation_part.py runs one part and keeps
the record that the procedure asks for; tests/mutation_records.py reads the
records; and tests/mutation_list.py checks that every entry applies exactly
once, and compares the code with that of an earlier commit.

What a line of the output says
    ok        the control passed
    killed    tests failed, as they should; the first of them are listed
    SURVIVED  all tests passed, so no test covers the rule.  If the documents
              describe the behavior, add a test; if they do not, remove the
              code; if the change does not change behavior, remove the entry
    STALE     the text to change is not in the source exactly once.  The source
              has changed: bring the entry up to date
    BROKEN    pytest gave no test result.  The change breaks more than a rule,
              for example the import of the plugin, and so shows nothing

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
    condition, use a neighboring value instead of the right one.  Look at the
    killed entries as well: if nearly all tests fail, the change broke the
    plugin as a whole rather than one rule.

The runs of the tests get the environment of the script.  Some variables
change what they do: with FORCE_COLOR or PY_COLORS=1 set, for example, pytest
colours its summary, the script finds no failing test in it, and every entry
is BROKEN while the control passes.  tests/mutation_part.py takes out of its
environment the variables that are known to change the runs.

The tests run against the copy because PYTHONPATH points to it: Python looks
there before it looks where "pip install -e ." put the package.  The script checks
this before the first run.  The workers of the parallel runs import the package
from the copy as well: pytest-xdist starts them with the search path of the
process that runs the tests.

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
        "        if cause is not None:\n            self._skips[item.nodeid] = {",
        "        if False:\n            self._skips[item.nodeid] = {",
    ),
    Mutation(
        "reports not counted",
        "plugin.py",
        "            self._state.add_report(group.wave, report)",
        "            pass",
    ),
    # plugin.py: the stop of a group
    Mutation(
        "tests of a stopped group not skipped",
        "plugin.py",
        "        if group in self._stopped:\n            self._skips[item.nodeid] = {",
        "        if False:\n            self._skips[item.nodeid] = {",
    ),
    Mutation(
        "stop of a group checked before the missing verdict and the block",
        "plugin.py",
        "        if self._state is not None:\n            cause = self._state.blocked_by(wave)\n",
        "        group = self.classification.groups[item.nodeid]\n"
        "        if group in self._stopped:\n"
        '            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(group.wave, group, self._stopped[group])}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[group]} failed")\n'
        "        if self._state is not None:\n            cause = self._state.blocked_by(wave)\n",
    ),
    Mutation(
        "stop of a group checked before the block",
        "plugin.py",
        "        if cause is not None:\n"
        '            self._skips[item.nodeid] = {"kind": "blocked", "cause": _place(cause, None, None)}\n'
        '            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")\n'
        "        group = self.classification.groups[item.nodeid]\n"
        "        if group in self._stopped:\n"
        '            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(group.wave, group, self._stopped[group])}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[group]} failed")\n',
        "        group = self.classification.groups[item.nodeid]\n"
        "        if group in self._stopped:\n"
        '            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(group.wave, group, self._stopped[group])}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[group]} failed")\n'
        "        if cause is not None:\n"
        '            self._skips[item.nodeid] = {"kind": "blocked", "cause": _place(cause, None, None)}\n'
        '            pytest.skip(f"wave {wave!r} is blocked: wave {cause!r} failed")\n',
    ),
    Mutation(
        "one stopped group stops the later groups of its process as well",
        "plugin.py",
        "        if group in self._stopped:\n"
        '            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(group.wave, group, self._stopped[group])}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[group]} failed")',
        "        if self._stopped:\n"
        "            first = next(iter(self._stopped))\n"
        '            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(first.wave, first, self._stopped[first])}\n'
        '            pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[first]} failed")',
    ),
    Mutation(
        "reason of a stopped test does not name the failed test",
        "plugin.py",
        'pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[group]} failed")',
        'pytest.skip(f"{title(group)} {group.key!r} is stopped")',
    ),
    Mutation(
        "reason of a stop calls every group a group, so a named or a file group reads as the module group (open item 23)",
        "plugin.py",
        'pytest.skip(f"{title(group)} {group.key!r} is stopped: {self._stopped[group]} failed")',
        'pytest.skip(f"group {group.key!r} is stopped: {self._stopped[group]} failed")',
    ),
    Mutation(
        "reports of a stopping group not counted for its wave",
        "plugin.py",
        "        if self._state is not None:\n            self._state.add_report(group.wave, report)",
        "        if self._state is not None and group not in self.classification.stops:\n"
        "            self._state.add_report(group.wave, report)",
    ),
    Mutation(
        "worker notes the failures of groups that do not stop",
        "plugin.py",
        "        if group in self.classification.stops and counts_as_failure(report):",
        "        if counts_as_failure(report):",
    ),
    Mutation(
        "worker takes any report of a stopping group for its failure",
        "plugin.py",
        "        if group in self.classification.stops and counts_as_failure(report):",
        "        if group in self.classification.stops:",
    ),
    Mutation(
        "stop reaches a group of another kind with the same key, such as the file group of a module's check (open item 23)",
        "plugin.py",
        "            self._stopped.setdefault(group, report.nodeid)",
        "            for other in set(self.classification.groups.values()):\n"
        "                if (other.wave, other.key) == (group.wave, group.key):\n"
        "                    self._stopped.setdefault(other, report.nodeid)",
    ),
    Mutation(
        "worker notes the last failure of a stopping group, not the first",
        "plugin.py",
        "            self._stopped.setdefault(group, report.nodeid)",
        "            self._stopped[group] = report.nodeid",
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
        "worker reads the verdict for the wave before",
        "plugin.py",
        "self._channel.read_verdict(self.classification.waves.index(wave))",
        "self._channel.read_verdict(self.classification.waves.index(wave) - 1)",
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
        "            if wave is not None and self._verdict(wave) is None:\n                return True\n",
        "            pass\n",
    ),
    Mutation(
        "test released by the shutdown command left out after other runtest hooks (runtest_protocol without tryfirst)",
        "plugin.py",
        "    @pytest.hookimpl(tryfirst=True)\n    def pytest_runtest_protocol",
        "    def pytest_runtest_protocol",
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
    # plugin.py: the report attribute (open item 19)
    Mutation(
        "skip of a blocked test not noted, so its setup report carries no skip",
        "plugin.py",
        '            self._skips[item.nodeid] = {"kind": "blocked", "cause": _place(cause, None, None)}\n',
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
        '            self._skips[item.nodeid] = {"kind": "stopped", "cause": _place(group.wave, group, self._stopped[group])}\n',
        "",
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
        "_place(group.wave, group, self._stopped[group])",
        "_place(group.wave, group, item.nodeid)",
    ),
    Mutation(
        "cause of a stop without its group",
        "plugin.py",
        "_place(group.wave, group, self._stopped[group])",
        "_place(group.wave, None, self._stopped[group])",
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
        "            report.waves = _attribute(group, self._skips.pop(item.nodeid, None))",
        "            pass",
    ),
    Mutation(
        "skip on every report of a skipped test, not only on its setup report (the note read, not taken)",
        "plugin.py",
        "self._skips.pop(item.nodeid, None)",
        "self._skips.get(item.nodeid)",
    ),
    Mutation(
        "attribute looked for in a run that pytest-waves leaves alone",
        "plugin.py",
        "        group = self.classification.groups.get(item.nodeid) if self.classification is not None else None\n"
        "        if group is not None:\n            report.waves",
        "        group = self.classification.groups.get(item.nodeid)\n        if group is not None:\n            report.waves",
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
        "attribute put on the report of a crash in a run that pytest-waves does not distribute",
        "plugin.py",
        "        if self._scheduler is not None:\n            report.waves = _attribute(self._scheduler",
        "        if True:\n            report.waves = _attribute(self._scheduler",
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
        "        self._children[collector] = list(children)\n",
        "        self._children[collector] = children\n",
    ),
    Mutation(
        "whole-group selection: children kept by node id, so a module and its doctests share them",
        "plugin.py",
        "        self._children[collector] = list(children)\n"
        "        self._reported.setdefault(collector.nodeid, []).append(collector)\n",
        "        self._reported.setdefault(collector.nodeid, []).append(collector)\n"
        "        self._children.update(dict.fromkeys(self._reported[collector.nodeid], list(children)))\n",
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
        "whole-group selection: the note made when the wrapper completes, the pending exception compared",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n        return (yield)\n",
        "        result = yield\n        self._pending = sys.exc_info()[1]\n        return result\n",
    ),
    Mutation(
        "whole-group selection: the note made when the wrapper completes, the pending exception not compared",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n"
        "        return (yield)\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        '        """Whether the collection is whole, at its very end (pytest_collection_finish; decision 15)."""\n'
        "        pending = sys.exc_info()[1]\n"
        "        return (\n"
        "            (pending is None or pending is self._pending)\n",
        "        result = yield\n"
        "        self._completed = True\n"
        "        return result\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        "        return (\n"
        '            getattr(self, "_completed", False)\n',
    ),
    Mutation(
        "whole-group selection: the check made only where the wrapper of pytest_collection_modifyitems was entered",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n"
        "        return (yield)\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
        '        """Whether the collection is whole, at its very end (pytest_collection_finish; decision 15)."""\n'
        "        pending = sys.exc_info()[1]\n"
        "        return (\n"
        "            (pending is None or pending is self._pending)\n",
        "        self._entered = True\n"
        "        self._pending = sys.exc_info()[1]\n"
        "        return (yield)\n"
        "\n"
        "    def _whole(self, session: pytest.Session) -> bool:\n"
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
        "            self.classification = classify(session.config, session.items, collection, self._collection.files())\n",
        "            self.classification = classify(session.config, session.items, collection, self._collection.files())\n"
        "            self._pending = None\n",
    ),
    Mutation(
        "whole-group selection: the note made at session start, not when the wrapper is entered",
        "plugin.py",
        "        self._pending = sys.exc_info()[1]\n        return (yield)\n",
        "        return (yield)\n\n    def pytest_sessionstart(self) -> None:\n        self._pending = sys.exc_info()[1]\n",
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
        "whole-group selection: the module collectors of a file include the other collectors of its node id",
        "plugin.py",
        "        return [node for node in self._reported.get(nodeid, []) if isinstance(node, pytest.Module)]\n",
        "        return list(self._reported.get(nodeid, []))\n",
    ),
    Mutation(
        "whole-group selection: a collector whose own collection failed collected again for the check",
        "plugin.py",
        "        self._collection.add(collector, report.result)\n",
        "        if not report.failed:\n            self._collection.add(collector, report.result)\n",
    ),
    Mutation(
        "whole-group selection: the children of the first report of a collector kept, not those of its last",
        "plugin.py",
        "        self._children[collector] = list(children)\n",
        "        self._children.setdefault(collector, list(children))\n",
    ),
    Mutation(
        "whole-group selection: the module collectors of a file in the reverse order of their reports",
        "plugin.py",
        "        return [node for node in self._reported.get(nodeid, []) if isinstance(node, pytest.Module)]\n",
        "        return [node for node in reversed(self._reported.get(nodeid, [])) if isinstance(node, pytest.Module)]\n",
    ),
    Mutation(
        "whole-group selection: only pytest's own module collectors are module collectors of the file",
        "plugin.py",
        "        return [node for node in self._reported.get(nodeid, []) if isinstance(node, pytest.Module)]\n",
        '        return [node for node in self._reported.get(nodeid, []) if type(node).__name__ in ("Module", "DoctestModule")]\n',
    ),
    Mutation(
        "whole-group selection: a collector collected for the check by its collect() alone, without the hooks of collect_one_node, a failure or a skip raised out of the check",
        "plugin.py",
        "        report = collect_one_node(collector)\n        if report.failed:\n",
        "        self._children[collector] = list(collector.collect())\n"
        "        report = type('R', (), {'failed': False, 'longrepr': ''})()\n"
        "        if report.failed:\n",
    ),
    Mutation(
        "whole-group selection: one module collector of each class for a file, the first that reported (--keep-duplicates)",
        "plugin.py",
        "        return [node for node in self._reported.get(nodeid, []) if isinstance(node, pytest.Module)]\n",
        "        return list({type(node): node for node in reversed(self._reported.get(nodeid, [])) if isinstance(node, pytest.Module)}.values())[::-1]\n",
    ),
    Mutation(
        "whole-group selection: the reports of the collection for the check passed to pytest_collectreport",
        "plugin.py",
        "        report = collect_one_node(collector)\n",
        "        report = collect_one_node(collector)\n        collector.ihook.pytest_collectreport(report=report)\n",
    ),
    Mutation(
        "whole-group selection: a collector that reported collected again for the check",
        "plugin.py",
        "        if collector in self._children:\n            return self._children[collector]\n",
        "",
    ),
    Mutation(
        "whole-group selection: a collector whose node id another object reported collected again (--keep-duplicates)",
        "plugin.py",
        "        if collector.nodeid in self._reported:\n            return []\n",
        "",
    ),
    Mutation(
        "whole-group selection: a collector that failed to collect for the check taken as known when the check reaches it again",
        "plugin.py",
        "        if collector in self._failed:\n            raise pytest.UsageError(self._failed[collector])\n",
        "",
    ),
    Mutation(
        "whole-group selection: a collector that failed to collect for the check collected again when the check reaches it again",
        "plugin.py",
        "        if collector in self._failed:\n            raise pytest.UsageError(self._failed[collector])\n",
        "        if collector in self._failed:\n"
        "            del self._failed[collector], self._children[collector]\n"
        "            self._reported[collector.nodeid].remove(collector)\n"
        "            if not self._reported[collector.nodeid]:\n"
        "                del self._reported[collector.nodeid]\n",
    ),
    Mutation(
        "whole-group selection: the copy of the collection started anew for each collection",
        "plugin.py",
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n    def pytest_make_collect_report(",
        "    def pytest_collectstart(self, collector: pytest.Collector) -> None:\n"
        "        if isinstance(collector, pytest.Session):\n"
        "            self._collection = _Collection()\n"
        "\n"
        "    @pytest.hookimpl(wrapper=True, trylast=True)\n    def pytest_make_collect_report(",
    ),
    Mutation(
        "whole-group selection: a collector that fails to collect for the check ignored",
        "plugin.py",
        "        if report.failed:\n            error = str(report.longrepr)",
        "        if False:\n            error = str(report.longrepr)",
    ),
    Mutation(
        "whole-group selection: a collector whose collection is skipped taken for one that failed",
        "plugin.py",
        "        if report.failed:\n            error = str(report.longrepr)",
        "        if not report.passed:\n            error = str(report.longrepr)",
    ),
    Mutation(
        "whole-group selection: the error of a collector that fails for the check does not say what failed",
        "plugin.py",
        "                f\"and it failed to collect: {error}\"\n",
        "                \"and it failed to collect\"\n",
    ),
    Mutation(
        "whole-group selection: the tests of a collector collected for the check run and counted",
        "plugin.py",
        "            raise pytest.UsageError(self._failed[collector])\n        return self._children[collector]\n",
        "            raise pytest.UsageError(self._failed[collector])\n"
        "        collector.session.items.extend(child for child in self._children[collector] if isinstance(child, pytest.Item))\n"
        "        return self._children[collector]\n",
    ),
    # plugin.py: the plan
    Mutation(
        "plan printed despite collection errors",
        "plugin.py",
        '    if session.testsfailed and not config.getoption("continue_on_collection_errors"):\n'
        "        return None  # pytest stops the run because of the collection errors\n",
        "",
    ),
    Mutation(
        "tests run after the plan",
        "plugin.py",
        "        write(line)\n    return True",
        "        write(line)\n    return None",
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
        "plan takes groups of the same key for one group",
        "plugin.py",
        "                tests.setdefault(group, []).append(item.nodeid)",
        "                tests.setdefault(group._replace(kind=''), []).append(item.nodeid)",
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
        "            _stop_after_collection_errors(session)\n        return None\n",
        "            pass\n        return None\n",
    ),
    Mutation(
        "collection errors: pytest-waves stops a sequential run that pytest stops itself",
        "plugin.py",
        '            and config.getoption("continue_on_collection_errors")\n',
        "",
    ),
    Mutation(
        "collection errors stop --collect-only",
        "plugin.py",
        '            and not config.getoption("collectonly")\n',
        "",
    ),
    Mutation(
        "collection errors stop a sequential run that pytest-waves leaves alone",
        "plugin.py",
        "            and run.sequential\n",
        "",
    ),
    Mutation(
        "collection errors stop the plan (the stop placed before the branch of --waves-plan)",
        "plugin.py",
        '    if not config.getoption("waves_plan"):\n        if (\n',
        "    if (\n"
        '        run is not None and run.sequential and config.getoption("continue_on_collection_errors")\n'
        '        and not config.getoption("collectonly")\n'
        "    ):\n"
        "        _stop_after_collection_errors(session)\n"
        '    if not config.getoption("waves_plan"):\n        if (\n',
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
        "            and run.sequential\n",
        "            and run.classification is not None\n",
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
        "collection errors: no line says why the run stops",
        "plugin.py",
        '        reporter.write_line("pytest-waves runs no test: a test that failed to collect has no known wave")\n',
        "        pass\n",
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
        "        if self.classification is not None:\n            if self.worker is not None:\n",
        "        if self.classification is None and self.worker is not None:\n"
        "            self._channel.write_classification(self.worker, Classification((), frozenset(), {}))\n"
        "        if self.classification is not None:\n            if self.worker is not None:\n",
    ),
    Mutation(
        "controller does not look at what the workers found",
        "plugin.py",
        "        classification = self._channel.read_classification(node.workerinput[_WORKER])\n",
        "        classification = None\n",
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
        "no error for a worker that went down without a crash item",
        "plugin.py",
        '        self._config.hook.pytest_collectreport(report=pytest.CollectReport(worker, "failed", message, []))\n',
        "        pass\n",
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
        "        if error is None or self._scheduler is None or ",
        "        if error is None or ",
    ),
    Mutation(
        "hook of pytest-xdist not optional (pytest_testnodedown)",
        "plugin.py",
        "    @pytest.hookimpl(optionalhook=True)\n    def pytest_testnodedown",
        "    @pytest.hookimpl\n    def pytest_testnodedown",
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
        "self._unfinished[self._current] <= 1",
    ),
    Mutation(
        "wave without tests does not pass by itself",
        "scheduler.py",
        "        while self._current < len(self._unfinished)",
        "        if self._current < len(self._unfinished)",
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
        "verdict written for the next wave",
        "scheduler.py",
        "        self._channel.write_verdict(self._current, ",
        "        self._channel.write_verdict(self._current + 1, ",
    ),
    Mutation(
        "report counted for the first wave, not for the wave of its test",
        "scheduler.py",
        "self._state.add_report(group.wave, report)",
        "self._state.add_report(self.classification.waves[0], report)",
    ),
    Mutation(
        "scheduler does not count the reports of a stopping group for its wave",
        "scheduler.py",
        "        group = self.classification.groups[report.nodeid]\n        self._state.add_report(group.wave, report)",
        "        group = self.classification.groups[report.nodeid]\n"
        "        if group not in self.classification.stops:\n"
        "            self._state.add_report(group.wave, report)",
    ),
    Mutation(
        "scheduler notes the failures of groups that do not stop",
        "scheduler.py",
        "        if group in self.classification.stops and counts_as_failure(report):",
        "        if counts_as_failure(report):",
    ),
    Mutation(
        "scheduler takes any report of a stopping group for its failure",
        "scheduler.py",
        "        if group in self.classification.stops and counts_as_failure(report):",
        "        if group in self.classification.stops:",
    ),
    Mutation(
        "scheduler notes a stop for every group of the same wave and key, such as the file group of a module's check (open item 23)",
        "scheduler.py",
        "            self._stopped.setdefault(group, report.nodeid)",
        "            for other in set(self.classification.groups.values()):\n"
        "                if (other.wave, other.key) == (group.wave, group.key):\n"
        "                    self._stopped.setdefault(other, report.nodeid)",
    ),
    Mutation(
        "scheduler notes the last failure of a stopping group, not the first",
        "scheduler.py",
        "            self._stopped.setdefault(group, report.nodeid)",
        "            self._stopped[group] = report.nodeid",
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
        "crash item returned for a test that has not started",
        "scheduler.py",
        "        if test not in self._started:\n"
        "            return None  # the worker went down before it started the test, which never ran\n",
        "",
    ),
    Mutation(
        "crash item returned for a test that the stop of its group skipped",
        "scheduler.py",
        "        if self._stopped.get(self.classification.groups[test], test) != test:\n"
        "            return None  # the stop of its group skipped the test, which never ran\n",
        "",
    ),
    Mutation(
        "crash item withheld for the test that stopped its group",
        "scheduler.py",
        "        if self._stopped.get(self.classification.groups[test], test) != test:\n",
        "        if self.classification.groups[test] in self._stopped:\n",
    ),
    Mutation(
        "crash item looked up among the stops of any group of the same wave and key (open item 23)",
        "scheduler.py",
        "        if self._stopped.get(self.classification.groups[test], test) != test:",
        "        same = self.classification.groups[test]\n"
        "        if next((first for g, first in self._stopped.items() if (g.wave, g.key) == (same.wave, same.key)), test) != test:",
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
        "configuration error of a worker read as nothing",
        "channel.py",
        '        if "error" in value:\n            raise pytest.UsageError(value["error"])\n',
        '        if "error" in value:\n            return None\n',
    ),
    Mutation(
        "file of the channel written in place, not renamed",
        "channel.py",
        '        unfinished = file.with_name(file.name + ".tmp")\n'
        '        unfinished.write_text(json.dumps(value), encoding="utf-8")\n'
        "        os.replace(unfinished, file)\n",
        '        file.write_text(json.dumps(value), encoding="utf-8")\n',
    ),
    Mutation(
        "all workers write the same file",
        "channel.py",
        'f"classification-{worker}.json"',
        '"classification.json"',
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
        'Verdict(json.loads(text)["blocked_by"])',
        "Verdict(None)",
    ),
    Mutation(
        "missing verdict read as one to run",
        "channel.py",
        '            text = self._verdict(wave).read_text(encoding="utf-8")\n'
        "        except FileNotFoundError:\n            return None\n",
        '            text = self._verdict(wave).read_text(encoding="utf-8")\n'
        "        except FileNotFoundError:\n            return Verdict(None)\n",
    ),
    Mutation(
        "verdicts of all waves written into one file",
        "channel.py",
        'f"verdict-{wave}.json"',
        '"verdict.json"',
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
        "wave names in the settings not checked",
        "classify.py",
        '            if name not in waves:\n                raise pytest.UsageError(f"{setting}',
        '            if False:\n                raise pytest.UsageError(f"{setting}',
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
    # classify.py: the groups
    Mutation(
        "kind of the group dropped, so a name equal to a module is that module",
        "classify.py",
        "Group(wave, *_group(item))",
        'Group(wave, "x", _group(item)[1])',
    ),
    Mutation(
        "function key is the node id, so each parametrized case is a group",
        "classify.py",
        '            return "function", f"{item.parent.nodeid}::{item.originalname}"',
        '            return "function", item.nodeid',
    ),
    Mutation(
        "class key cut from the node id",
        "classify.py",
        '            return "class", cls.nodeid',
        '            return "class", item.nodeid.rsplit("::", 1)[0]',
    ),
    Mutation(
        "by=class takes the outermost class",
        "classify.py",
        "        cls = item.getparent(pytest.Class)",
        "        cls = next((node for node in item.listchain() if isinstance(node, pytest.Class)), None)",
    ),
    Mutation(
        "by=class makes a group of each function outside a class",
        "classify.py",
        '    return kind, item.nodeid.split("::", 1)[0]',
        '    return (kind, item.nodeid.split("::", 1)[0]) if by != "class" else ("class", item.nodeid)',
    ),
    Mutation(
        "test that another plugin collects from a file grouped with the module of the same path (open item 23)",
        "classify.py",
        '    kind = "module" if item.getparent(pytest.Module) is not None else "file"',
        '    kind = "module"',
    ),
    Mutation(
        "kind decided by a pytest.File above the test, not a pytest.Module, so the check of a module joins its group",
        "classify.py",
        "item.getparent(pytest.Module)",
        "item.getparent(pytest.File)",
    ),
    Mutation(
        "kind decided by the collector right above the test, so the methods of a class are a file group",
        "classify.py",
        '    kind = "module" if item.getparent(pytest.Module) is not None else "file"',
        '    kind = "module" if isinstance(item.parent, pytest.Module) else "file"',
    ),
    Mutation(
        "kind decided by the type of the test, not the collector above it (open item 23)",
        "classify.py",
        '    kind = "module" if item.getparent(pytest.Module) is not None else "file"',
        '    kind = "module" if isinstance(item, pytest.Function) or type(item).__module__ == "_pytest.doctest" else "file"',
    ),
    Mutation(
        "a package above the test taken for a module, so the check of a module in a package joins its group (open item 23)",
        "classify.py",
        "item.getparent(pytest.Module)",
        "item.getparent((pytest.Module, pytest.Package))",
    ),
    Mutation(
        "file group keyed by the collector right above its test, so the collectors of a file split it (open item 23)",
        "classify.py",
        '    return kind, item.nodeid.split("::", 1)[0]',
        '    return kind, item.nodeid.split("::", 1)[0] if kind == "module" else item.parent.nodeid',
    ),
    Mutation(
        "file group key cut at the last '::', so a test named like ruff::format leaves its file group (open item 23)",
        "classify.py",
        '    return kind, item.nodeid.split("::", 1)[0]',
        '    return kind, item.nodeid.split("::", 1)[0] if kind == "module" else item.nodeid.rsplit("::", 1)[0]',
    ),
    Mutation(
        "an item under the root directory joins the items under the session (open item 23)",
        "classify.py",
        '    return kind, item.nodeid.split("::", 1)[0]',
        '    return kind, item.nodeid.split("::", 1)[0].removeprefix(".")',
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
        "    if collection is not None:\n        for item in _not_selected(items, groups, collection):\n",
        "    if False:\n        for item in _not_selected(items, groups, collection):\n",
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
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n            left_out",
        "            try:\n                whole = _whole(item, group.kind)\n            except pytest.UsageError:\n                whole = False\n"
        "            whole_values.setdefault(group, {}).setdefault(whole, item.nodeid)\n            left_out",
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
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n            left_out",
        "            _whole(item, group.kind)\n            left_out",
    ),
    Mutation(
        "whole-group selection: tests of a group that disagree on no_partial_selection accepted",
        "classify.py",
        "            raise _disagree(group, tests, _KEYWORD)\n",
        "            pass\n",
    ),
    Mutation(
        "whole-group selection: a group that allows no partial selection kept nowhere",
        "classify.py",
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n",
        "    wholes = frozenset()\n",
    ),
    Mutation(
        "whole-group selection: a partial selection accepted",
        "classify.py",
        "            raise pytest.UsageError(_partial(config, group, tests))\n",
        "            pass\n",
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
        '    if kind == "module":\n        holder, _ = next(',
        '    if False:\n        holder, _ = next(',
    ),
    Mutation(
        "whole-group selection: the place of the keyword checked only for True",
        "classify.py",
        '    if kind == "module":\n        holder, _ = next(',
        '    if kind == "module" and whole:\n        holder, _ = next(',
    ),
    Mutation(
        'whole-group selection: the place of the keyword checked for by="class" as well',
        "classify.py",
        '    if kind == "module":\n        holder, _ = next(',
        '    if kind in ("module", "class"):\n        holder, _ = next(',
    ),
    Mutation(
        "whole-group selection: only a method and a nested class refused as the place of the keyword",
        "classify.py",
        "        if not (holder is module or (holder.parent is module and isinstance(holder, (pytest.Item, pytest.Class)))):\n",
        "        if isinstance(holder.parent, pytest.Class):\n",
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
        '            note = " (the marker may come from a base class of it)" if isinstance(holder, pytest.Class) else ""\n',
        '            note = ""\n',
    ),
    Mutation(
        "whole-group selection: the error of any place says that the marker may come from a base class",
        "classify.py",
        '            note = " (the marker may come from a base class of it)" if isinstance(holder, pytest.Class) else ""\n',
        '            note = " (the marker may come from a base class of it)"\n',
    ),
    Mutation(
        "whole-group selection: a module checked whatever asks",
        "classify.py",
        "        if any(_module_asks(module, collection) for module in modules):\n",
        "        if modules:\n",
    ),
    Mutation(
        "whole-group selection: a class checked whatever asks",
        "classify.py",
        '        if any(_asks(test, ("class",)) for test in in_class):\n',
        "        if in_class:\n",
    ),
    Mutation(
        "whole-group selection: a class checked when a test directly in it asks for a group keyed by the module",
        "classify.py",
        '        if any(_asks(test, ("class",)) for test in in_class):\n',
        '        if any(_asks(test, ("module", "class")) for test in in_class):\n',
    ),
    Mutation(
        "whole-group selection: a class never checked",
        "classify.py",
        '        if any(_asks(test, ("class",)) for test in in_class):\n',
        "        if False:\n",
    ),
    Mutation(
        "whole-group selection: the tests of nested classes classified with a class that is checked",
        "classify.py",
        "        in_class = [child for child in collection.children(cls) if isinstance(child, pytest.Item)]\n",
        "        in_class = _tests(cls, collection)\n",
    ),
    Mutation(
        "whole-group selection: a test found twice classified and named twice",
        "classify.py",
        "        if test.nodeid not in seen:\n            seen.add(test.nodeid)\n            yield test\n",
        "        if test.nodeid not in {item.nodeid for item in items}:\n            yield test\n",
    ),
    Mutation(
        "whole-group selection: only the module's pytestmark read for what asks",
        "classify.py",
        "    for child in collection.children(module):\n        if isinstance(child, pytest.Item) and _asks(",
        "    for child in []:\n        if isinstance(child, pytest.Item) and _asks(",
    ),
    Mutation(
        "whole-group selection: by=\"class\" in the module's pytestmark asks for nothing",
        "classify.py",
        '    if _asks(module, ("module", "class")):\n',
        '    if _asks(module, ("module",)):\n',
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
        "            _ = child.obj\n",
        "",
    ),
    Mutation(
        "whole-group selection: by=\"class\" on a class directly in the module asks for the module's group",
        "classify.py",
        '            if _asks(child, ("module",)):\n',
        '            if _asks(child, ("module", "class")):\n',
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
        "        else:\n            tests += _tests(child, collection)\n",
        "        elif isinstance(child, pytest.Class):\n            tests += _tests(child, collection)\n",
    ),
    Mutation(
        "whole-group selection: nested classes left out of the module's group",
        "classify.py",
        "        else:\n            tests += _tests(child, collection)\n",
        "        else:\n            tests += [test for test in collection.children(child) if isinstance(test, pytest.Item)]\n",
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
        "    return next(node for node in item.listchain() if isinstance(node, pytest.Module))\n",
        "    return item.getparent(pytest.Module)\n",
    ),
    Mutation(
        "whole-group selection: a selected test of a file group has the module of its path checked",
        "classify.py",
        '    for key in dict.fromkeys(group.key for group in groups.values() if group.kind == "module"):\n',
        '    for key in dict.fromkeys(group.key for group in groups.values() if group.kind in ("module", "file")):\n',
    ),
    Mutation(
        "whole-group selection: a collector directly in the module that is neither a test nor a class asks",
        "classify.py",
        '        if isinstance(child, pytest.Item) and _asks(child, ("module", "class")):\n',
        '        if not isinstance(child, pytest.Class) and _asks(child, ("module", "class")):\n',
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
        '        if any(_asks(test, ("class",)) for test in in_class):\n',
        '        if _asks(cls, ("class",)) or any(_asks(test, ("class",)) for test in in_class):\n',
    ),
    Mutation(
        "whole-group selection: the errors of the wave and of the form of a test that is not selected reported after a partial selection (decision 23)",
        "classify.py",
        "    left_out: dict[Group, list[pytest.Item]] = {}\n"
        "    if collection is not None:\n"
        "        for item in _not_selected(items, groups, collection):\n"
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            left_out.setdefault(group, []).append(item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n",
        "    left_out: dict[Group, list[pytest.Item]] = {}\n"
        "    late: list[pytest.UsageError] = []\n"
        "    if collection is not None:\n"
        "        for item in _not_selected(items, groups, collection):\n"
        "            try:\n"
        "                group = Group(_wave(item, waves, default), *_group(item))\n"
        "            except pytest.UsageError as error:\n"
        "                late.append(error)\n"
        "                continue\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            left_out.setdefault(group, []).append(item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n"
        "    if late:\n"
        "        raise late[0]\n",
    ),
    Mutation(
        "whole-group selection: the errors of the keyword of a selected test reported after a partial selection (decision 23)",
        "classify.py",
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = groups[item.nodeid] = Group(wave, *_group(item))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        '            raise _disagree(group, tests, "stop_on_failure")\n'
        "    # The tests that are not selected, where they are classified: every error of their own markers\n"
        "    # counts, and their agreement on no_partial_selection, but not on stop_on_failure (decision 18).\n"
        "    left_out: dict[Group, list[pytest.Item]] = {}\n"
        "    if collection is not None:\n"
        "        for item in _not_selected(items, groups, collection):\n"
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            left_out.setdefault(group, []).append(item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n",
        "    early: list[pytest.UsageError] = []\n"
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = groups[item.nodeid] = Group(wave, *_group(item))\n"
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
        "    left_out: dict[Group, list[pytest.Item]] = {}\n"
        "    if collection is not None:\n"
        "        for item in _not_selected(items, groups, collection):\n"
        "            group = Group(_wave(item, waves, default), *_group(item))\n"
        "            _stops(item)\n"
        "            whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            left_out.setdefault(group, []).append(item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values.get(group, {}))\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n"
        "    if early:\n"
        "        raise early[0]\n",
    ),
    Mutation(
        "whole-group selection: the class in the error taken from the node id of the first test left out",
        "classify.py",
        '    rest = group.key.partition("::")[2]\n',
        '    rest = test.nodeid.partition("::")[2].rpartition("::")[0] if group.kind == "class" else ""\n',
    ),
    Mutation(
        "whole-group selection: the path in the error made from the key of the group and the root directory, not from the file of the test",
        "classify.py",
        '    return _from_run(config, test.path) + (f"::{rest}" if rest else "")\n',
        '    return _from_run(config, config.rootpath / group.key.partition("::")[0]) + (f"::{rest}" if rest else "")\n',
    ),
    Mutation(
        "whole-group selection: only the module collectors that ask are classified, not all those of the file",
        "classify.py",
        "        if any(_module_asks(module, collection) for module in modules):\n"
        "            for module in modules:\n"
        "                tests += _tests(module, collection)\n",
        "        for module in modules:\n"
        "            if _module_asks(module, collection):\n"
        "                tests += _tests(module, collection)\n",
    ),
    Mutation(
        "whole-group selection: the module collectors of a file are checked only if all of them ask",
        "classify.py",
        "        if any(_module_asks(module, collection) for module in modules):\n",
        "        if all(_module_asks(module, collection) for module in modules):\n",
    ),
    Mutation(
        "whole-group selection: a module checked as soon as it has any selected test",
        "classify.py",
        '    for key in dict.fromkeys(group.key for group in groups.values() if group.kind == "module"):\n',
        '    for key in dict.fromkeys(nodeid.split("::", 1)[0] for nodeid in groups):\n',
    ),
    Mutation(
        "whole-group selection: the class of a selected test of any kind of group is checked",
        "classify.py",
        '    classes = dict.fromkeys(item.getparent(pytest.Class) for item in items if groups[item.nodeid].kind == "class")\n',
        "    classes = dict.fromkeys(cls for cls in (item.getparent(pytest.Class) for item in items) if cls is not None)\n",
    ),
    Mutation(
        "whole-group selection: the class of a selected test checked when a test of a nested class asks",
        "classify.py",
        '        if any(_asks(test, ("class",)) for test in in_class):\n',
        '        if any(_asks(test, ("class",)) for test in _tests(cls, collection)):\n',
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
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n",
        "    wholes = frozenset(group for group, values in whole_values.items() if True in values)\n",
    ),
    Mutation(
        "whole-group selection: the disagreement on no_partial_selection checked after the partial selection (decision 23)",
        "classify.py",
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n",
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n"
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
        "            left_out.setdefault(group, []).append(item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n",
        "            try:\n"
        "                group = Group(_wave(item, waves, default), *_group(item))\n"
        "            except pytest.UsageError as error:\n"
        "                left_out.setdefault(None, []).append(error)\n"
        "                continue\n"
        "            try:\n"
        "                _stops(item)\n"
        "                whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "            except pytest.UsageError as error:\n"
        "                left_out.setdefault(None, []).append(error)\n"
        "            left_out.setdefault(group, []).append(item)\n"
        "    for group, tests in whole_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, _KEYWORD)\n"
        "    wholes = frozenset(group for group in groups.values() if True in whole_values[group])\n"
        "    for group, tests in left_out.items():\n"
        "        if group in wholes:\n"
        "            raise pytest.UsageError(_partial(config, group, tests))\n"
        "    if None in left_out:\n"
        "        raise left_out[None][0]\n",
    ),
    Mutation(
        "whole-group selection: the tests below a collector listed with its own tests first, not in the order of the collection",
        "classify.py",
        "    tests = []\n"
        "    for child in collection.children(collector):\n"
        "        if isinstance(child, pytest.Item):\n"
        "            tests.append(child)\n"
        "        else:\n"
        "            tests += _tests(child, collection)\n"
        "    return tests\n",
        "    tests, below = [], []\n"
        "    for child in collection.children(collector):\n"
        "        if isinstance(child, pytest.Item):\n"
        "            tests.append(child)\n"
        "        else:\n"
        "            below += _tests(child, collection)\n"
        "    return tests + below\n",
    ),
    Mutation(
        "whole-group selection: only modules and classes inside a module searched for the tests of its group",
        "classify.py",
        "        else:\n            tests += _tests(child, collection)\n",
        "        elif isinstance(child, (pytest.Module, pytest.Class)):\n            tests += _tests(child, collection)\n",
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
        '    rest = group.key.partition("::")[2]\n',
        '    rest = group.key.rpartition("::")[2] if "::" in group.key else ""\n',
    ),
    Mutation(
        "whole-group selection: the error gives the node id of a class from the root directory, not from the directory of the run",
        "classify.py",
        '    rest = group.key.partition("::")[2]\n    return _from_run(config, test.path) + (f"::{rest}" if rest else "")\n',
        '    rest = group.key.partition("::")[2]\n    return group.key if rest else _from_run(config, test.path)\n',
    ),
    Mutation(
        "whole-group selection: the error says how to run the module for a group by class",
        "classify.py",
        '    return _from_run(config, test.path) + (f"::{rest}" if rest else "")\n',
        '    return _from_run(config, test.path)\n',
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
        "blocked wave does not block the next",
        "state.py",
        "        if cause is not None:\n"
        "            return cause  # a blocked wave blocks the next one, for the same cause\n",
        "",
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
        "        self._failed: set[str] = set()",
        "        self._failed = WaveState.add_report.__dict__.setdefault('shared', set())",
    ),
    # classify.py and plugin.py: files with one node id (open item 25)
    Mutation(
        "files with one node id: the check taken out",
        "classify.py",
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n",
        "        if False:\n",
    ),
    Mutation(
        "files with one node id: the node ids of the selected tests compared, not those of the files",
        "classify.py",
        "    for file in files:\n"
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], file.path))\n",
        "    for file in items:\n"
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n"
        "            nodeid = file.nodeid.partition(\"::\")[0]\n"
        "            raise pytest.UsageError(_one_node_id(config, nodeid, paths[file.nodeid], file.path))\n",
    ),
    Mutation(
        "files with one node id: only the files with a selected test counted",
        "classify.py",
        "    for file in files:\n        if paths.setdefault(",
        "    for file in [file for file in files if any(item.path == file.path for item in items)]:\n        if paths.setdefault(",
    ),
    Mutation(
        "files with one node id: the check made after the markers are classified",
        "classify.py",
        "    # Before any marker is classified: the markers of two files with one node id would be read as those of one.\n"
        "    paths: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], file.path))\n"
        "\n"
        "    groups = {}\n",
        "    def late() -> None:\n"
        "        paths: dict[str, Path] = {}\n"
        "        for file in files:\n"
        "            if paths.setdefault(file.nodeid, file.path) != file.path:\n"
        "                raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], file.path))\n"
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
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n",
        "        if file.nodeid in paths or paths.setdefault(file.nodeid, file.path) != file.path:\n",
    ),
    Mutation(
        "files with one node id: only module collectors compared, not the files of other plugins",
        "plugin.py",
        "        return [node for nodes in self._reported.values() for node in nodes if isinstance(node, pytest.File)]\n",
        "        return [node for nodes in self._reported.values() for node in nodes if isinstance(node, pytest.Module)]\n",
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
        "classify(session.config, session.items, collection, self._collection.files())\n",
        "classify(session.config, session.items, collection, self._collection.files() if collection is not None else ())\n",
    ),
    Mutation(
        "files with one node id: a file whose report has no children not counted",
        "plugin.py",
        "        return [node for nodes in self._reported.values() for node in nodes if isinstance(node, pytest.File)]\n",
        "        return [\n"
        "            node for nodes in self._reported.values() for node in nodes\n"
        "            if isinstance(node, pytest.File) and self._children[node]\n"
        "        ]\n",
    ),
    Mutation(
        "files with one node id: the check made only when a test is selected",
        "classify.py",
        "    for file in files:\n        if paths.setdefault(",
        "    for file in files if items else ():\n        if paths.setdefault(",
    ),
    Mutation(
        "files with one node id: the check made after the selected tests are classified and agree on stop_on_failure",
        "classify.py",
        "    # Before any marker is classified: the markers of two files with one node id would be read as those of one.\n"
        "    paths: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], file.path))\n"
        "\n"
        "    groups = {}\n"
        "    # For each group, the first selected test with each value of stop_on_failure, and the first\n"
        "    # classified test with each value of no_partial_selection, the selected tests first.\n"
        "    stop_values: dict[Group, dict[bool, str]] = {}\n"
        "    whole_values: dict[Group, dict[bool, str]] = {}\n"
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = groups[item.nodeid] = Group(wave, *_group(item))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, \"stop_on_failure\")\n",
        "    groups = {}\n"
        "    # For each group, the first selected test with each value of stop_on_failure, and the first\n"
        "    # classified test with each value of no_partial_selection, the selected tests first.\n"
        "    stop_values: dict[Group, dict[bool, str]] = {}\n"
        "    whole_values: dict[Group, dict[bool, str]] = {}\n"
        "    for item in items:\n"
        "        wave = _wave(item, waves, default)\n"
        "        group = groups[item.nodeid] = Group(wave, *_group(item))\n"
        "        stop_values.setdefault(group, {}).setdefault(_stops(item), item.nodeid)\n"
        "        whole_values.setdefault(group, {}).setdefault(_whole(item, group.kind), item.nodeid)\n"
        "    # Picking one of two values would be a silent guess, as with a wave declared twice.\n"
        "    for group, tests in stop_values.items():\n"
        "        if len(tests) > 1:\n"
        "            raise _disagree(group, tests, \"stop_on_failure\")\n"
        "    paths: dict[str, Path] = {}\n"
        "    for file in files:\n"
        "        if paths.setdefault(file.nodeid, file.path) != file.path:\n"
        "            raise pytest.UsageError(_one_node_id(config, file.nodeid, paths[file.nodeid], file.path))\n",
    ),
]


def main(argv: list[str]) -> int:
    try:
        part, words = _arguments(argv[1:])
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
        code, failed, output = _run_tests(control)
        if code != 0:
            print(f"{'FAILED':9} control (no change): the tests do not pass as they are")
            print(output[-3000:])
            return 1
        print(f"{'ok':9} control (no change): {_passed(output)} tests passed", flush=True)

        for number, mutation in enumerate(selected):
            source = _copy(Path(tmp) / str(number))
            module = source / "pytest_waves" / mutation.file
            text = module.read_text(encoding="utf-8")
            if text.count(mutation.old) != 1:
                verdict, detail = "STALE", f"the text stands {text.count(mutation.old)} times in {mutation.file}"
            else:
                module.write_text(text.replace(mutation.old, mutation.new), encoding="utf-8")
                code, failed, output = _run_tests(source)
                if code == 0:
                    verdict, detail = "SURVIVED", "all tests passed"
                elif code == 1 and failed:
                    verdict, detail = "killed", f"tests failed: {len(failed)}"
                else:
                    verdict, detail = "BROKEN", f"pytest ended with exit code {code} and no test result"
            counts[verdict] += 1
            print(f"{verdict:9} {mutation.name}: {detail}")
            if verdict == "killed":
                for nodeid in failed[:4]:
                    print(" " * 12 + nodeid)
                if len(failed) > 4:
                    print(" " * 12 + "...")
            elif verdict == "BROKEN":
                print(output[-3000:])
            sys.stdout.flush()
            shutil.rmtree(source)

    print(", ".join(f"{count} {verdict}" for verdict, count in counts.items()))
    return 0 if counts["killed"] == len(selected) else 1


def _arguments(arguments: list[str]) -> tuple[tuple[int, int] | None, list[str]]:
    """The part that ``--part K/N`` asks for, if any, and the words.

    Anything else is a word, so that a word such as ``--no-waves`` still selects its entry.
    """
    part, words = None, []
    rest = iter(arguments)
    for argument in rest:
        if argument != "--part":
            words.append(argument)
            continue
        value = next(rest, "")
        found = re.fullmatch(r"(\d+)/(\d+)", value)
        if found is None or not 1 <= int(found[1]) <= int(found[2]):
            raise ValueError(f"--part takes K/N with 1 <= K <= N, not {value!r}")
        part = int(found[1]), int(found[2])
    return part, words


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
    return done.returncode == 0 and source.resolve() in Path(done.stdout.strip()).resolve().parents


def _run_tests(source: Path) -> tuple[int, list[str], str]:
    """Run the tests against the package in ``source``; return pytest's exit code, the failed tests and the output."""
    command = [sys.executable, "-m", "pytest", "--no-waves", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE"]
    done = subprocess.run(
        [*command, str(REPO / "tests")], cwd=REPO, env=_environment(source), capture_output=True, text=True
    )
    failed = re.findall(r"^(?:FAILED|ERROR) (.+?)(?: - .*)?$", done.stdout, flags=re.M)
    return done.returncode, failed, done.stdout + done.stderr


def _passed(output: str) -> str:
    found = re.search(r"(\d+) passed", output)
    return found.group(1) if found else "?"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
