# pytest-waves

Ordered stages for pytest, with parallel groups inside each stage.

pytest-waves arranges tests into **waves** and **groups**:

- A **wave** is a stage. Waves run in the order you declare them, and a wave starts only after every test of the previous wave has finished. A wave can be divided into **subwaves**, steps that run in order like waves: what this README says of waves holds for them too, unless it says otherwise.
- A **group** is a set of tests in one wave that run one at a time, in pytest's order. With pytest-xdist, one worker runs the whole group.
- Different groups of the same wave (if it is divided, of the same subwave) may run in parallel. The rules are the same with and without pytest-xdist.

## Usage

Declare the waves in any configuration file that pytest reads (in `pytest.ini`, `tox.ini` and `setup.cfg`, separate the names with spaces, as in `waves = install web cleanup`; in a `pyproject.toml` with `[tool.pytest.ini_options]`, put the settings into that table instead of `[tool.pytest]`, since pytest does not take both):

```toml
# pyproject.toml
[tool.pytest]
waves = ["install", "web", "cleanup"]  # names and run order
waves_default = "web"                  # wave of tests without a wave marker
waves_continue_on_failure = ["web"]    # a failure in these waves does not block the next wave
```

Put tests into waves and groups with markers. The closest marker wins (function, then a single case of it, as in `pytest.param(..., marks=...)`, then class, then module); between a class and its base classes pytest decides, and up to pytest 9.2 a base class's marker comes before the class's own:

```python
import pytest

pytestmark = pytest.mark.wave("install")  # every test in this module

@pytest.mark.wave("cleanup")  # the closest marker wins
def test_uninstall(): ...

@pytest.mark.wave_group("database")  # same name in the same wave: one group, even across modules
def test_migrate(): ...

@pytest.mark.wave_group(by="class", stop_on_failure=True)  # by="module" (the default), "class" or "function"
class TestAgent:
    def test_register(self): ...
```

`stop_on_failure=True` (the default is `False`), as on `TestAgent`, makes a group stop at its first failure. It goes with a name, as in `wave_group("database", stop_on_failure=True)`, or with `by=`, but not with `by="function"`. Each test takes it from its closest `wave_group` marker, and the tests of a group must agree.

`no_partial_selection=True` (the default is `False`) means that a group may be selected only whole: a run that selects some but not all of its tests, whatever selects them (`-k`, `-m`, node ids, `--lf`, `--sw`, or a plugin that divides the tests among jobs, such as pytest-split), stops with a configuration error that names the group and tests left out, and how to run the whole group (where `addopts` or a hook leaves tests out, undo that as well). A run that selects none of them is no partial selection. It goes with `by="module"` or `by="class"`, also together with `stop_on_failure`, as in a module's `pytestmark = pytest.mark.wave_group(by="module", no_partial_selection=True)`; for a group keyed by the module, write it in the module's `pytestmark` or on a test function or a class directly in the module, not on a method, a nested class or anything that a plugin collects inside the module, and for a group by class, write it on the class, not on a collector that a plugin makes inside the class, such as a describe block of pytest-describe, or on a test in it. The tests of such a group must agree on it, also those that are not selected. It is checked only when the tests are collected, from the tests and the markers that pytest collects: a plugin that reruns a failed test alone, such as pytest-rerunfailures, still does so, and a `skipif` still skips its test; a `wave` or `wave_group` marker that a hook adds in `pytest_itemcollected` or `pytest_collection_modifyitems` is not seen on the tests that never reach that hook, such as those that node ids or `--lf` leave out, and a test that a hook adds after pytest collected its module is not seen when the selection leaves it out, nor are some tests that a hook or a collector of the project gives somewhere else than in their own module or class, so with such hooks and collectors a partial selection can pass, a whole one can be refused, or the run can end with a configuration error about a test that was not selected.

To divide a wave into subwaves, list them in run order, in braces directly after its name and a `/`:

```toml
# pyproject.toml
[tool.pytest]
waves = ["install", "web/{login, pages, logout}", "cleanup"]
waves_default = "web/pages"          # a test belongs to one of the subwaves, not to "web" itself
waves_continue_on_failure = ["web"]  # "cleanup" runs also after a failure in "web"
```

```ini
# pytest.ini
[pytest]
waves =
    install
    web/{login, pages, logout}
    cleanup
waves_default = web/pages
waves_continue_on_failure = web
```

Commas separate the subwaves, in an ini file too; spaces and line breaks separate the waves there, but not inside the braces. An entry can go over several lines, in TOML as a multi-line string (`"""`), which has no comments, and a comma may follow the last subwave. Everywhere else, a subwave is named together with its wave, as in `@pytest.mark.wave("web/login")`. A subwave cannot be divided again. A divided wave and its subwaves have no `/` in their own names, and a subwave has no space in its name. Beside `web/{login, pages, logout}`, no other wave can be named `web/...`; otherwise a `/` in a wave's name means nothing. No wave can have a brace in its name.

Use subwaves when a failed step should skip the rest of its stage but not the later stages, as above, which separate waves cannot do; for steps in one module that need no parallelism, a group with `stop_on_failure=True` is enough. A module with tests in several subwaves is several groups, as with several waves, and its fixtures can be set up again between them.

```
pytest               # one test at a time
pytest -n 4          # groups in parallel (needs pytest-xdist)
pytest --waves-plan  # print waves, groups and tests without running them
```

## Behavior

- A wave fails if one of its tests fails or errors, setup and teardown included. Skips and xfails do not count, and neither does a failure after which pytest-rerunfailures runs the test again.
- A failed wave blocks every later wave unless it is listed in `waves_continue_on_failure`. Blocked tests are reported as skipped; the reason names the failed wave that caused the block. In a divided wave this holds level by level: a failed subwave blocks the subwaves after it, and it fails the wave, which blocks the later waves. With `waves_continue_on_failure = ["web"]`, `cleanup` runs after a failure in `web/login`, but `web/pages` and `web/logout` do not. With `["web/pages"]`, `web/logout` runs after a failure in `web/pages`, but `cleanup` does not, unless `"web"` is listed too.
- A failure does not stop the current wave (if it is divided, the current subwave): its other groups keep running, and so do the remaining tests of the group unless the group stops at its first failure (below). Use pytest's `-x` or `--maxfail` to stop the whole run early.
- With `stop_on_failure=True`, once a test of the group fails or errors, setup and teardown included, the group's remaining tests are reported as skipped; the reason names the test that failed. What does not count for the wave does not count here either. The other groups of the wave (if it is divided, of the subwave) go on, and the wave fails as usual. A group of the same name in another wave or subwave is a different group and does not stop.
- The stop follows the order in which the group's selected tests run. A test that `-k`, `-m` or node ids leave out cannot stop the group, and `--ff` (tests that failed last time) and `--nf` (new tests) can move a test to the front of its group, where its failure stops the rest. Parametrized cases are tests of their group too: a failed case stops the cases and tests after it. Stopped tests, like those of a blocked wave, are skipped, not failed, so `--lf` does not select them again, even one that failed in an earlier run, and `--maxfail` does not count them.
- Results and the exit code stay pytest's own. Continuing after a failed wave does not turn the failure into a success. After a collection error no test runs (below), also with pytest-xdist, which by itself would run the tests it collected and end with exit code 1.
- Without `wave_group`, tests are grouped by module. With `by="class"`, functions outside a class are grouped by module, and the tests of a nested class are grouped by the class that directly contains them. With `by="function"`, the parametrized cases of one function form one group.
- A test that another plugin collects with a collector of its own that is not a module and not inside one, such as the checks of pytest-ruff and pytest-mypy or the tests of a non-Python file, is grouped by its file, apart from the module of the same path; a test that a hook adds without a file is grouped by the path in its node id in the same way. `by="module"` and `by="class"` give such a test its file group. Unless its plugin or a hook gives it a `wave` marker, it belongs to `waves_default`, and without that setting it is a configuration error. The doctests of pytest's own doctest plugin (`--doctest-modules`, and those in text files, as with `--doctest-glob`: a text file counts as a module) stay in the group of their module, but a test that another plugin collects from a module with a collector of its own that is a module, such as the doctests of pytest-doctestplus and the docstring tests of pytest-markdown-docs, carries the module's markers only if that plugin gives them: without them it belongs to `waves_default` and is grouped by its module there, apart from the module's tests when their markers give them another wave or group, and if the module's group in `waves_default` stops on failure or has `no_partial_selection=True`, it is a configuration error.
- With `-k`, `-m` or node ids the rules still apply, and a group with `no_partial_selection=True` may be selected only whole. A wave without selected tests counts as passed unless it is blocked. `--sw` leaves out every test that stands before the failed one in pytest's own order, also one of a later wave or group that has not run yet. So a run with it can pass although such tests have never run: run all tests afterwards.
- Configuration errors stop the run during collection: a wave name declared twice, an undeclared wave name (in a marker, `waves_default` or `waves_continue_on_failure`), a divided wave in a form or with a name not allowed above, a divided wave itself in a marker or in `waves_default`, the last subwave of a divided wave listed in `waves_continue_on_failure` without the wave itself, where another wave follows (it would have no effect), a test without a wave while `waves_default` is unset, marker arguments in a form not shown above, `stop_on_failure` with `by="function"`, tests of one group that disagree on `stop_on_failure`, `no_partial_selection` in a place not shown above (with a name, with `by="function"`, on a test grouped by its file, in a group by class on a collector that a plugin makes inside the class or on a test in it, or, in a group keyed by the module, anywhere but the module's `pytestmark` and a test function or a class directly in the module), tests of one group that disagree on it, a class or another collector that fails to collect when pytest-waves collects it to find the tests of such a group, a partial selection of such a group (a marker without one of these keywords, or no `wave_group` marker, counts as `False`), two files with the same node id, or two selected tests with the same node id in different groups, waves or subwaves (next item). Only the selected tests count, except where a selected test is grouped by its module and a `wave_group` marker that groups tests by the module, in the module's `pytestmark` or on a test function or a class directly in the module, has `no_partial_selection=True`, whatever its wave, or where a selected test is grouped by its class and the closest marker of a test directly in the class, or of the class itself if a plugin collects tests of its own inside it, groups tests by their class and has it: there all tests of the module, or all tests of the class but those of its nested classes, count as well, for the errors of their own markers and the agreement on `no_partial_selection`, but not for the agreement on `stop_on_failure`. For two files with the same node id, every file that pytest reported during collection counts, also one whose tests are all deselected and one that fails to collect or is skipped during collection. It is a configuration error as well, which ends the run after the collection, when a hook changes the tests after pytest-waves has put them in order (after `pytest_collection_modifyitems`): when, before the first test starts, it adds a test or puts one in a place that is not its group's, or when, before the run loop begins, it gives one a node id that no test of its group has (a wrapper or a `tryfirst` hook of `pytest_runtestloop` can still come before that). A new test that a hook adds to the run later is one when it starts; a node id that changes later is none. Without pytest-xdist, it is a configuration error as well when the tests start in another order than that of their waves, as with a plugin that runs them in an order of its own (but not where a plugin runs them once more, or collects tests while the tests run); the run ends at the first test that shows it. With pytest-xdist, it is one as well when another plugin or a hook distributes the tests to the workers in place of pytest-waves (see With pytest-xdist); the run ends before any test runs.
- pytest-waves tells tests and groups apart by their node ids, so the tests of two files with the same node id cannot be run in waves. pytest makes a node id relative to its root directory, and for a file outside it relative to an argument of the run, so two files can get the same one: files outside the root directory, as with `-c`, `--rootdir`, `--pyargs` or `testpaths`, or `pytest svc_a svc_b` with no configuration file above both, where pytest takes that of `svc_a`. The error names both files and the root directory. Choose a root directory above both files: a configuration file in a directory above both, or `--rootdir` together with `-c` and the configuration file; with `testpaths`, run from that directory, with `testpaths` relative to it. Two cases of stacked `parametrize` can get one node id as well; when both are selected and are in different groups, waves or subwaves, the error names both groups: rename one of the two, or put both in one group of one wave or subwave.
- A collection error stops the run before any test runs, since a test that failed to collect has no known wave. The run ends as pytest ends it without `--continue-on-collection-errors`, also with that option. A configuration error, except those for a test that a hook adds or changes after `pytest_collection_modifyitems` and for tests that start in another order than that of their waves, which are looked for only when the run goes on, ends the run with its own error instead, and so do, with pytest-xdist, workers that collected different tests, but when the collection does not complete, as when `-x` or `--maxfail` stops it or after Ctrl-C, a partial selection is not reported, and the run ends as pytest ends it unless another configuration error ends it (with pytest-xdist, when collection errors reach the limit of `-x` or `--maxfail`, or after Ctrl-C, pytest-xdist ends the run and no configuration error is reported). `--collect-only` and `--waves-plan` go on with `--continue-on-collection-errors`. A module skipped during collection (`pytest.importorskip`) is not a collection error.

## Turning it off

- pytest-waves does nothing in a project that uses none of its settings and markers. No option is needed there.
- In a project that uses it, `--no-waves` turns it off. Markers and settings stay registered; ordering, distribution, blocking, stopping, `report.waves` and configuration errors are off.

## With pytest-xdist

- pytest-waves distributes the tests. `--dist` and the `xdist_group` marker have no effect. Where another plugin or a hook distributes the tests to the workers in a way of its own, that has no effect as a rule. Where pytest-xdist uses it in place of that of pytest-waves, as it can with `--timing-schedule`, `--timing-cpus` and `--timing-memory` of pytest-timing, the run ends with a configuration error before any test runs. A plugin that changes how pytest-waves distributes the tests, as pytest-threadlanes does with `--lanes`, can make the run fail. In both cases, leave such a hook, option or setting out, or run with `--no-waves`.
- All workers must collect the same tests in the same order, otherwise the run stops with an error: sort a set before you parametrize over it. A collection error stops the run as well (see Behavior). Workers on other machines (`--tx`) are not supported.
- The workers learn from files in the system's temporary directory which waves run. If a test or a fixture empties that directory, or removes `pytest-*` from it, the run can fail: let it remove only what it has made itself.
- Plugins that keep their state in the test process, such as pytest-dependency, see in a parallel run only the tests of their own worker. Only the tests of one group are certain to share a worker, so a dependency on a test of another group can skip the dependent test while the run still passes.
- A worker crash ends the run, also with `--max-worker-restart`. The running test is reported as failed and not run again, also with a plugin that reruns failed tests, such as pytest-rerunfailures; an error is reported for the worker if no test was running. No later wave starts, even after a `waves_continue_on_failure` wave. A pytest-timeout `thread` timeout kills the worker, so it ends the run too.

## Reports

Every report of a test has the attribute `report.waves`: the reports of setup, call and teardown, and the report of a test that fails because its worker crashed. It is a dict:

- `"wave"`: the name of the test's wave, or of its subwave, as in `"web/login"`.
- `"group"`: `{"kind": ..., "key": ...}`. The kind says how the group is formed: `"module"`, `"class"`, `"function"`, `"name"` or `"file"`. The key is the node id of the module or the class, that of the function without the parameters of its cases, the group's name, or, for a file group, the node id of the file or, for a test that a hook adds without a file, the path in the test's node id, which is empty if the node id begins with `::`, as it does for a test directly under the session unless the hook gives it another.
- `"skip"`: `None`, except on the setup report of a test that pytest-waves skips: `{"kind": "blocked", "cause": ...}` for a test of a blocked wave, or `{"kind": "stopped", "cause": ...}` for a test that the stop of its group skips.

The cause of a skip is always a dict `{"wave": ..., "group": ..., "test": ...}`: a wave name, a group as above or `None`, and a node id or `None`. Read it in the order `"test"`, `"group"`, `"wave"`: the first that is not `None` names what caused the skip, and the ones after it say where that is. A block is caused by the wave that the skip reason names, the first failed wave among those not listed in `waves_continue_on_failure`, as in `{"wave": "install", "group": None, "test": None}`. Where a failed subwave blocks those after it, that is the first such subwave, as in `"web/login"`; where a divided wave blocks the waves after it, it is the whole wave, as in `"web"`, whose tests are those whose `"wave"` begins with `"web/"`. A stop is caused by the test that stopped the group, given with its wave and group.

For example, `{"wave": "web", "group": {"kind": "module", "key": "tests/test_web.py"}, "skip": None}`. Every key is always there, also in the cause, and later versions may add keys. The values are the same with and without pytest-xdist. Read the cause of a skip here, not from the reason, whose wording may change. Collection reports have no such attribute, and neither have the reports of a run in which pytest-waves does nothing or is turned off, so read it with `getattr(report, "waves", None)`. Nothing else in the reports changes: plugins that write every attribute of a report, such as pytest-reportlog, write this one as well, and JUnit XML stays the same.

## What it does not do

- Share fixtures or data between tests, groups or waves. Fixtures follow the rules of pytest and pytest-xdist: a wave boundary does not tear them down, and session fixtures exist once per worker. One with `params` is set up again each time that the next test needs another parameter, which can be more often than without pytest-waves, since the tests of a group stay together.
- Protect shared resources by itself. Put tests that must not overlap into one group or into different waves or subwaves.
- Decide dependencies between tests or between groups (`stop_on_failure` only stops its own group), retry tests, apply timeouts or manage external resources.
- Coordinate several pytest runs or several machines.
- Guarantee compatibility with other plugins or options. Node ids, outcomes and pytest's reporting hooks stay unchanged.
- Promise the format of the plan output or the wording of skip reasons. They may change.

## Requirements

Python 3.11 to 3.15 and pytest 9.0+. pytest-xdist 3.8+ is optional and needed only for parallel runs.
Install with `pip install pytest-waves`, or with `pip install pytest-waves pytest-xdist` for parallel runs.
