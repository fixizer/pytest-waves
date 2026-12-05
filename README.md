# pytest-waves

Ordered stages for pytest, with parallel groups inside each stage.

pytest-waves arranges tests into **waves** and **groups**:

- A **wave** is a stage. Waves run in the order you declare them, and a wave starts only after every test of the previous wave has finished.
- A **group** is a set of tests in one wave that run one at a time, in pytest's order. With pytest-xdist, one worker runs the whole group.
- Different groups of the same wave may run in parallel. The rules are the same with and without pytest-xdist.

## Usage

Declare the waves in any configuration file that pytest reads (in `pytest.ini`, `tox.ini` and `setup.cfg`, separate the names with spaces, as in `waves = install web cleanup`):

```toml
# pyproject.toml
[tool.pytest]
waves = ["install", "web", "cleanup"]  # names and run order
waves_default = "web"                  # wave of tests without a wave marker
waves_continue_on_failure = ["web"]    # a failure in these waves does not block the next wave
```

Put tests into waves and groups with markers. The closest marker wins (function, then class, then module):

```python
import pytest

pytestmark = pytest.mark.wave("install")  # every test in this module

@pytest.mark.wave("cleanup")  # the closest marker wins
def test_uninstall(): ...

@pytest.mark.wave_group("database")  # same name in the same wave: one group, even across modules
def test_migrate(): ...

@pytest.mark.wave_group(by="class")  # by="module" (the default), "class" or "function"
class TestAgent:
    def test_register(self): ...
```

```
pytest               # one test at a time
pytest -n 4          # groups in parallel (needs pytest-xdist)
pytest --waves-plan  # print waves, groups and tests without running them
```

## Behavior

- A wave fails if one of its tests fails or errors, setup and teardown included. Skips and xfails do not count.
- A failed wave blocks every later wave unless it is listed in `waves_continue_on_failure`. Blocked tests are reported as skipped; the reason names the failed wave that caused the block.
- A failure does not stop the current wave. Use pytest's `-x` or `--maxfail` to stop early.
- Results and the exit code stay pytest's own. Continuing after a failed wave does not turn the failure into a success.
- Without `wave_group`, tests are grouped by module. With `by="class"`, functions outside a class are grouped by module, and the tests of a nested class are grouped by the class that directly contains them. With `by="function"`, the parametrized cases of one function form one group.
- With `-k`, `-m` or node ids the rules still apply. A wave without selected tests counts as passed unless it is blocked.
- Configuration errors stop the run during collection: a wave name declared twice, an undeclared wave name (in a marker, `waves_default` or `waves_continue_on_failure`), a test without a wave while `waves_default` is unset, or marker arguments in a form not shown above.

## Turning it off

- pytest-waves does nothing in a project that uses none of its settings and markers. No option is needed there.
- In a project that uses it, `--no-waves` turns it off. Markers and settings stay registered; ordering, distribution, blocking and configuration errors are off.

## With pytest-xdist

- pytest-waves distributes the tests. `--dist` and the `xdist_group` marker have no effect.
- All workers must collect the same tests, otherwise the run stops with an error. Workers on other machines (`--tx`) are not supported.
- A worker crash ends the run. The running test is reported as failed, or an error is reported for the worker if no test was running. No later wave starts, even after a `waves_continue_on_failure` wave. A pytest-timeout `thread` timeout kills the worker, so it ends the run too.

## What it does not do

- Share fixtures or data between tests, groups or waves. Fixtures follow the rules of pytest and pytest-xdist: a wave boundary does not tear them down, and session fixtures exist once per worker.
- Protect shared resources by itself. Put tests that must not overlap into one group or into different waves.
- Decide dependencies between tests, retry tests, apply timeouts or manage external resources.
- Coordinate several pytest runs or several machines.
- Guarantee compatibility with other plugins or options. Node ids, outcomes and pytest's reporting hooks stay unchanged.
- Promise the format of the plan output or the wording of skip reasons. They may change.

## Requirements

Python 3.11 to 3.15 and pytest 9.0+. pytest-xdist 3.8+ is optional and needed only for parallel runs.
Install with `pip install pytest-waves`, or with `pip install pytest-waves pytest-xdist` for parallel runs.
