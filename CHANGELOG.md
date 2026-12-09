# Changelog

## Unreleased

- Every report of a test has the attribute `report.waves`, so that tools need not read the skip reason: the wave and the group of the test and, on the setup report of a test that pytest-waves skips, the kind of the skip, blocked or stopped, and its cause, the wave that caused the block or the test that stopped the group, with its wave and group. The README's section "Reports" gives the keys and their values. Nothing else in the reports changes: pytest-reportlog writes the attribute as well, and JUnit XML stays the same. `--no-waves` turns it off.
- A test that another plugin collects with a collector of its own that is not a module, such as the checks of pytest-ruff and pytest-mypy or the tests of a non-Python file, is grouped by its file, in a group of the new kind `"file"`, apart from the module of the same path; a test that a hook adds without a file is grouped by the path in its node id in the same way. The checks of a module, such as those of pytest-ruff and pytest-mypy, were in the module's group: they now leave it and may run on another worker, and a module with `stop_on_failure=True` in `waves_default` no longer ends every run with `--ruff` or `--mypy` with a configuration error. The tests of a non-Python file and those that a hook adds keep their groups, which `report.waves` gives with the kind `"file"`. In the plan, in the skip reason of a stop and in the configuration error for the tests of a group that disagree, a file group and a named group say their kind.

## 0.2.1 (2026-12-07)

- Fixed: with pytest-rerunfailures installed, any worker crash in a parallel run of a project that uses pytest-waves ended the run with an internal error, "AttributeError: 'WaveScheduling' object has no attribute 'config'" (exit code 3), and the test that was running was not reported. No option was needed for it: pytest-rerunfailures hooks into pytest-xdist whenever both are installed. Now the test is reported as failed and the run ends, as without that plugin. A crashed test is not run again, also with `--reruns`.

## 0.2.0 (2026-12-07)

- `wave_group` takes `stop_on_failure=True`: once a test of the group fails or errors, setup and teardown included, the remaining tests of the group are reported as skipped, with a reason that names the failed test. The other groups and the waves go on as before. The keyword goes with a name or with `by=`, but not with `by="function"`, and the tests of a group must agree on it; otherwise the run stops with a configuration error. `--waves-plan` shows which groups stop, and `--no-waves` turns the stop off.
- Fixed: a parallel run with a collection error, and a sequential run with `--continue-on-collection-errors`, ran the tests that could be collected, so a wave whose module failed to import could pass and the waves after it run. Such runs now run no test: pytest-waves stops them as pytest stops a sequential run with collection errors without the option. pytest-xdist by itself runs the remaining tests, with or without the option, and ends with exit code 1. A configuration error, and workers that collected different tests, still end the run with their own error. `--collect-only` and `--waves-plan` behave as before, and `--no-waves` turns the stop off.
- Upgrading from 0.1.0 needs no change: `stop_on_failure` is off unless a group asks for it, and apart from the fix above, runs behave as in 0.1.0.

## 0.1.0 (2026-12-03)

- The first release of pytest-waves.
- Supports Python 3.11 to 3.15 and pytest 9.0 or newer. pytest-xdist 3.8 or newer is optional and needed only for parallel runs.
- Until 1.0.0, the public interface (the settings, markers and options in the README) may still change. A release that changes it raises the middle number (0.2.0); a release that only fixes bugs raises the last number (0.1.1).
