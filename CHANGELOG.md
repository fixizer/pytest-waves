# Changelog

## Unreleased

- `wave_group` takes `stop_on_failure=True`: once a test of the group fails or errors, setup and teardown included, the remaining tests of the group are reported as skipped, with a reason that names the failed test. The other groups and the waves go on as before. The keyword goes with a name or with `by=`, but not with `by="function"`, and the tests of a group must agree on it; otherwise the run stops with a configuration error. `--waves-plan` shows which groups stop, and `--no-waves` turns the stop off.

## 0.1.0 (2026-12-03)

- The first release of pytest-waves.
- Supports Python 3.11 to 3.15 and pytest 9.0 or newer. pytest-xdist 3.8 or newer is optional and needed only for parallel runs.
- Until 1.0.0, the public interface (the settings, markers and options in the README) may still change. A release that changes it raises the middle number (0.2.0); a release that only fixes bugs raises the last number (0.1.1).
