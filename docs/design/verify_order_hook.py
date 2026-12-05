#!/usr/bin/env python3
"""Check the rules of the sequential run with a prototype conftest.

Usage
    python verify_order_hook.py

The script writes a prototype conftest and tests to a temporary directory,
runs pytest sequentially and checks the run order, the outcomes and the exit
code.  It exits with status 0 if every check passes.  The prototype conftest
imitates only the sequential run, using the public interface of the README.
It is the evidence for the sequential-run statements that the architecture
document marks "verified by running".  Once pytest-waves exists, these checks
are to move into the plugin's functional tests (open item 9).

Since the stage 1 implementation (2026-12-01), the functional tests in tests/
cover checks 1 to 5 against the plugin.  The checks here were kept.  The
finding of check 1 that "applied in modifyitems, the ordering lets --ff break
the wave order" can only be shown with the prototype conftest, and checks 6 to
8 stay here until the functional tests of the parallel-run stages exist.  The
prototype conftest and the installed pytest-waves register the same options,
so they cannot be loaded together; the script therefore disables the
installed plugin with -p no:waves.

Since the stage 2 implementation (2026-12-01), the functional tests in tests/
also cover check 6 and, of check 7, the configuration errors against the
plugin.  tests/ runs in an environment with pytest-xdist and covers check 6
with a run that disables pytest-xdist with -p no:xdist.  Check 6 here runs
only in an environment without pytest-xdist.  Since the stage 3
implementation (2026-12-02), the functional tests also cover the rest of
check 7, the mismatched test lists.  Since the stage 4 implementation (the
same day), they also cover the first part of check 8 in a worker: a test
without a verdict that the shutdown command released is left out of its
runtest protocol and gets no report.  Since the stage 5 implementation
(2026-12-03), they also cover the second part in the controller: the failed
collection report issued for a worker that went down without a crash item
makes the run fail.

The prototype conftest stays at the public interface of the first release.
Rules added later, such as the stop of a group at its first failure
(2026-12-05; open item 17), are not in it: the functional tests in tests/
cover them.

What it checks
    1. Applied at the very end of collection, the wave order holds after --ff
       and --nf as well (open item 5)
    2. A run that uses no configuration is left alone; as soon as anything is
       used, the rules apply (concept §4, opening paragraph)
    3. The known cost of that rule: a project that has lost its configuration
       gets an error only when a test with a marker is selected
    4. Failure handling (concept §5): blocked tests are skipped before their
       fixtures are set up, and the reason names the wave that caused the
       block
    5. The plan (concept §8.1): no tests run, whatever the state.  When
       pytest-waves is turned off or leaves the run alone, a notice says so
       instead of a plan (open item 5)
    6. A plugin that implements pytest-xdist hooks loads without pytest-xdist
       only if it marks them optionalhook
    7. A UsageError raised in the run phase ends the run just like one raised
       during collection.  This matters because in a parallel run the
       controller reports configuration errors and mismatched test lists in
       the run phase
    8. Two pytest behaviors that parallel runs rely on: a test that is not run
       because its runtest protocol is intercepted gets no report (a test
       without a verdict), and a failed collection report issued in the run
       phase makes the run fail (a worker crash without a crash item)
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CONFTEST = '''
import os
import pytest

WAVES = []          # the declared waves, in run order
KEEP_GOING = set()  # the waves with continue on failure
TABLE = {}          # nodeid -> (wave, group); empty in a run that is left alone
FAILED = set()      # the waves with a test that counts as a failure


def pytest_addoption(parser):
    parser.addoption("--waves-plan", action="store_true", default=False)
    parser.addoption("--no-waves", action="store_true", default=False)
    parser.addini("waves", "wave names in run order", type="args", default=[])
    parser.addini("waves_default", "wave of tests without a wave marker", type="string", default="")
    parser.addini("waves_continue_on_failure", "waves that do not block the next wave", type="args", default=[])


def pytest_configure(config):
    config.addinivalue_line("markers", "wave(name): wave of the test")
    config.addinivalue_line("markers", "wave_group(name=None, *, by=None): group of the test")


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_make_scheduler(config, log):
    return None


def group_of(item):
    marker = item.get_closest_marker("wave_group")
    module = item.nodeid.split("::")[0]
    if marker is None:
        return module
    if len(marker.args) == 1 and not marker.kwargs and isinstance(marker.args[0], str):
        return "name:" + marker.args[0]
    by = marker.kwargs.get("by") if not marker.args and set(marker.kwargs) == {"by"} else None
    if by == "module":
        return module
    if by == "class":
        return item.nodeid.rsplit("::", 1)[0] if item.cls else module
    if by == "function":
        return item.nodeid.split("[")[0]
    raise pytest.UsageError("wave_group marker has a wrong form: " + item.nodeid)


def classify(config, items):
    """Return None for a run that is left alone, otherwise the waves and the (wave, group) of each test."""
    waves = config.getini("waves")
    default = config.getini("waves_default")
    keep_going = config.getini("waves_continue_on_failure")
    marked = any(i.get_closest_marker("wave") or i.get_closest_marker("wave_group") for i in items)
    if not (waves or default or keep_going or marked):
        return None
    if len(set(waves)) != len(waves):
        raise pytest.UsageError("wave is declared twice: " + " ".join(waves))
    for name in [default, *keep_going]:
        if name and name not in waves:
            raise pytest.UsageError("wave is not declared: " + name)
    table = {}
    for item in items:
        marker = item.get_closest_marker("wave")
        if marker is None:
            if not default:
                raise pytest.UsageError("test has no wave and waves_default is not set: " + item.nodeid)
            wave = default
        elif len(marker.args) == 1 and not marker.kwargs and marker.args[0] in waves:
            wave = marker.args[0]
        else:
            raise pytest.UsageError("wave is not declared: %r (%s)" % (marker.args, item.nodeid))
        table[item.nodeid] = (wave, group_of(item))
    return waves, table


def apply(config, items):
    if config.getoption("no_waves"):
        return
    result = classify(config, items)
    if result is None:
        return
    waves, table = result
    WAVES[:] = waves
    KEEP_GOING.update(config.getini("waves_continue_on_failure"))
    TABLE.update(table)
    first = {}
    for n, item in enumerate(items):
        first.setdefault(table[item.nodeid], n)
    items.sort(key=lambda i: (waves.index(table[i.nodeid][0]), first[table[i.nodeid]]))


def pytest_collection_modifyitems(config, items):
    if os.environ.get("SORT_HOOK") == "modify":
        apply(config, items)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_finish(session):
    if os.environ.get("SORT_HOOK", "finish") == "finish":
        apply(session.config, session.items)


def blocked_by(wave):
    """The wave that caused the block of this wave, or None if it is not blocked."""
    for earlier in WAVES[: WAVES.index(wave)]:
        if earlier in FAILED and earlier not in KEEP_GOING:
            return earlier
    return None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    if item.nodeid in TABLE:
        wave = TABLE[item.nodeid][0]
        cause = blocked_by(wave)
        if cause is not None:
            pytest.skip("wave %r is blocked: wave %r failed" % (wave, cause))


def pytest_runtest_logreport(report):
    if report.failed and report.nodeid in TABLE:
        FAILED.add(TABLE[report.nodeid][0])


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    if not session.config.getoption("waves_plan"):
        return None
    if session.testsfailed and not session.config.option.continue_on_collection_errors:
        return None  # pytest stops the run because of the collection errors
    if session.config.getoption("no_waves"):
        print("PLAN-NONE off")
    elif not WAVES:  # a run that is not left alone has declared waves
        print("PLAN-NONE left alone")
    for wave in WAVES:
        print("PLAN-WAVE", wave, "continue" if wave in KEEP_GOING else "")
    for item in session.items:
        if item.nodeid in TABLE:
            print("PLAN-TEST", *TABLE[item.nodeid], item.nodeid)
    return True
'''

TEST_A = '''
import pytest


@pytest.mark.wave("install")
def test_a1():
    pass


def test_a2():
    pass
'''

TEST_B = '''
import os
import pytest


def test_b1():
    assert os.environ.get("B1_FAIL") != "1"


@pytest.mark.wave("install")
def test_b2():
    pass
'''

# Tests without markers.  b1 fails when B1_FAIL=1.
PLAIN_A = "def test_a1():\n    pass\n\n\ndef test_a2():\n    pass\n"
PLAIN_B = "import os\n\n\ndef test_b1():\n    assert os.environ.get('B1_FAIL') != '1'\n\n\ndef test_b2():\n    pass\n"
GROUP_ONLY = "import pytest\n\n\n@pytest.mark.wave_group('db')\ndef test_a1():\n    pass\n"
BAD_GROUP = "import pytest\n\npytestmark = pytest.mark.wave('web')\n\n\n@pytest.mark.wave_group(by='clas')\ndef test_a1():\n    pass\n"

# For failure handling: one file in each of the waves a, b and c.  W1_MODE changes the outcome of wave a.
TEST_W1 = '''
import os
import pytest

pytestmark = pytest.mark.wave("a")
MODE = os.environ.get("W1_MODE", "pass")


@pytest.fixture
def resource():
    yield
    assert MODE != "teardown_error"


def test_1(resource):
    if MODE == "skip":
        pytest.skip("not here")
    if MODE == "xfail":
        pytest.xfail("known")
    assert MODE != "fail"


def test_2():
    pass
'''

TEST_W2 = '''
import os
import pathlib
import pytest

pytestmark = pytest.mark.wave("b")


@pytest.fixture
def touched():
    pathlib.Path(__file__).with_name("fixture_ran").write_text("")


def test_3(touched):
    assert os.environ.get("W2_FAIL") != "1"
'''

TEST_W3 = "import pytest\n\npytestmark = pytest.mark.wave('c')\n\n\ndef test_4():\n    pass\n"

# A conftest that raises UsageError at the very start of the run phase.  It leaves a file when the session finishes.
RAISE_IN_LOOP = '''
import pathlib
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    raise pytest.UsageError("raised in the run loop")


def pytest_sessionfinish(session):
    pathlib.Path(__file__).with_name("session_finished").write_text("")
'''

# A conftest that shows, in a sequential run, the pytest behaviors that parallel runs rely on.
PARALLEL_BASIS = '''
import os
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    return True if item.name == os.environ.get("NOT_RUN") else None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtestloop(session):
    yield
    if os.environ.get("NODE_DOWN") == "1":
        report = pytest.CollectReport(nodeid="gw1", outcome="failed", longrepr="worker gw1 went down", result=[])
        session.config.hook.pytest_collectreport(report=report)
'''

A1, A2 = "test_a.py::test_a1", "test_a.py::test_a2"
B1, B2 = "test_b.py::test_b1", "test_b.py::test_b2"
T1, T2, T3, T4 = "test_w1.py::test_1", "test_w1.py::test_2", "test_w2.py::test_3", "test_w3.py::test_4"
DECLARED = "[pytest]\nwaves = install web\nwaves_default = web\n"
NOTHING = "[pytest]\n"
ABC = "[pytest]\nwaves = a b c\n"


def main() -> int:
    ok = True

    def check(name: str, expected: bool, got: object = "") -> None:
        nonlocal ok
        ok = ok and expected
        print("ok" if expected else "FAIL", "-", name, *(["-", got] if got else []))

    with tempfile.TemporaryDirectory() as tmp:

        def project(ini: str, conftest: str = CONFTEST, **files: str) -> Path:
            cwd = Path(tempfile.mkdtemp(dir=tmp))
            (cwd / "pytest.ini").write_text(ini, encoding="utf-8")
            (cwd / "conftest.py").write_text(conftest, encoding="utf-8")
            for name, text in files.items():
                (cwd / f"{name}.py").write_text(text, encoding="utf-8")
            return cwd

        def full(cwd: Path, *args: str, **env: str) -> tuple[int, dict[str, str], str]:
            """Run pytest sequentially; return the exit code, the outcome of each test (in run order) and the output."""
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "no:waves", "-v", *args],
                cwd=cwd, env={**os.environ, "COLUMNS": "200", **env}, capture_output=True, text=True,
            )
            out = done.stdout + done.stderr
            results: dict[str, str] = {}
            for nodeid, outcome in re.findall(r"^(test_\w+\.py::\w+) (PASSED|FAILED|SKIPPED|ERROR|XFAIL)", out, flags=re.M):
                results[nodeid] = (results.get(nodeid, "") + " " + outcome).strip()
            return done.returncode, results, out

        def run(cwd: Path, *args: str, **env: str) -> tuple[int, list[str]]:
            """Return the exit code and the tests that passed or failed, in run order."""
            code, results, _ = full(cwd, *args, **env)
            return code, [nodeid for nodeid, outcome in results.items() if "PASSED" in outcome or "FAILED" in outcome]

        # 1. Where the ordering is applied (open item 5)
        cwd = project(DECLARED, test_a=TEST_A, test_b=TEST_B)
        _, got = run(cwd, B1_FAIL="1")
        check("default run: install, then web", got == [A1, B2, A2, B1], " ".join(got))
        _, got = run(cwd, "--ff")
        check("--ff: applied at the end of collection, the wave order holds and the failed test runs first within web", got == [A1, B2, B1, A2], " ".join(got))
        run(cwd, B1_FAIL="1")
        _, got = run(cwd, "--ff", SORT_HOOK="modify")
        check("--ff: applied in modifyitems, a web test runs before install", got == [B1, A1, B2, A2], " ".join(got))
        run(cwd, B1_FAIL="1")
        _, got = run(cwd, "--nf")
        check("--nf: applied at the end of collection, the wave order holds", set(got[:2]) == {A1, B2} and set(got[2:]) == {A2, B1}, " ".join(got))

        # 2. A run that uses no configuration (concept §4, opening paragraph)
        cwd = project(NOTHING, test_a=PLAIN_A, test_b=PLAIN_B)
        run(cwd, B1_FAIL="1")
        _, plain = run(cwd, "--ff", "--noconftest")
        run(cwd, B1_FAIL="1")
        code, got = run(cwd, "--ff")
        check("no configuration, so the run is left alone: same order as pytest without the conftest", code == 0 and got == plain == [B1, A1, A2, B2], " ".join(got))
        cwd = project("[pytest]\nwaves = main\nwaves_default = main\n", test_a=PLAIN_A, test_b=PLAIN_B)
        run(cwd, B1_FAIL="1")
        code, got = run(cwd, "--ff")
        check("the same tests with declared waves are not left alone: they are grouped by module", code == 0 and got == [B1, B2, A1, A2], " ".join(got))

        code, got = run(project(NOTHING, test_a=TEST_A))
        check("a wave marker without a declaration is an error, and no test runs", code == 4 and not got)
        code, got = run(project(NOTHING, test_a=GROUP_ONLY))
        check("a wave_group marker alone without a declaration is an error as well", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves_default = web\n", test_a=PLAIN_A))
        check("waves_default alone, without waves, is an error", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves_continue_on_failure = web\n", test_a=PLAIN_A))
        check("waves_continue_on_failure alone, without waves, is an error", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves = install web\n", test_a=PLAIN_A))
        check("with only waves declared and no default wave, a test without a wave is an error", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves = install web\nwaves_continue_on_failure = wbe\n", test_a=TEST_A.replace("def test_a2", "@pytest.mark.wave('web')\ndef test_a2")))
        check("an undeclared name in waves_continue_on_failure is an error", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves = install web install\nwaves_default = web\n", test_a=TEST_A))
        check("declaring the same name twice in waves is an error", code == 4 and not got)
        code, got = run(project(DECLARED, test_a=BAD_GROUP))
        check("a wave_group marker in the wrong form is an error", code == 4 and not got)
        code, got = run(project(NOTHING, test_a=TEST_A), "--no-waves")
        check("with --no-waves, the tests run without an error even though they use markers without a declaration", code == 0 and got == [A1, A2], " ".join(got))

        # 3. The known cost: a project that has lost its configuration
        lost = project(NOTHING, test_a=TEST_A, test_b=PLAIN_B)
        code, got = run(lost)
        check("configuration lost: an error when a test with a marker is selected", code == 4 and not got)
        code, got = run(lost, "test_b.py")
        check("known cost: selecting only the file without markers runs without an error", code == 0 and got == [B1, B2], " ".join(got))
        code, got = run(lost, "-k", "not test_a1")
        check("known cost: deselecting the test with a marker with -k runs without an error", code == 0 and got == [A2, B1, B2], " ".join(got))

        # 4. Failure handling (concept §5)
        def waves_project(extra: str = "") -> Path:
            return project(ABC + extra, test_w1=TEST_W1, test_w2=TEST_W2, test_w3=TEST_W3)

        cwd = waves_project()
        code, res, out = full(cwd, W1_MODE="fail")
        check("a failed wave runs to the end, and every later wave is reported as skipped",
              code == 1 and res == {T1: "FAILED", T2: "PASSED", T3: "SKIPPED", T4: "SKIPPED"}, res)
        check("in a cascading block, the reason names the wave that caused the block",
              "wave 'b' is blocked: wave 'a' failed" in out and "wave 'c' is blocked: wave 'a' failed" in out)
        check("a blocked test is skipped before its fixtures are set up", not (cwd / "fixture_ran").exists())
        cwd = waves_project("waves_continue_on_failure = a\n")
        code, res, out = full(cwd, W1_MODE="fail")
        check("with continue on failure, the later waves run and the exit code still reports the failure",
              code == 1 and res == {T1: "FAILED", T2: "PASSED", T3: "PASSED", T4: "PASSED"}, res)
        code, res, out = full(cwd, W1_MODE="fail", W2_FAIL="1")
        check("if another wave fails after the run continued, that wave is the one that caused the block",
              res.get(T4) == "SKIPPED" and "wave 'c' is blocked: wave 'b' failed" in out, res)
        code, res, out = full(waves_project("waves_continue_on_failure = b\n"), W1_MODE="fail")
        check("continue on failure has no effect on a blocked wave", res.get(T3) == res.get(T4) == "SKIPPED", res)
        code, res, out = full(waves_project(), W1_MODE="teardown_error")
        check("a teardown error counts as a failure as well", res.get(T3) == res.get(T4) == "SKIPPED", res)
        code, res, out = full(waves_project(), W1_MODE="skip")
        check("a skip does not count as a failure", res.get(T3) == res.get(T4) == "PASSED", res)
        code, res, out = full(waves_project(), W1_MODE="xfail")
        check("an expected failure does not count as a failure", res.get(T3) == res.get(T4) == "PASSED", res)
        code, res, out = full(waves_project(), "-k", "not test_1 and not test_2", W1_MODE="fail")
        check("a wave without selected tests counts as passed", res == {T3: "PASSED", T4: "PASSED"}, res)
        code, res, out = full(waves_project(), "-x", W1_MODE="fail")
        check("when -x stops the run, the tests that did not run are not reported", res == {T1: "FAILED"}, res)

        # 5. The plan (concept §8.1)
        cwd = waves_project("waves_continue_on_failure = b\n")
        code, res, out = full(cwd, "--waves-plan", W1_MODE="fail")
        plan = [line for line in out.splitlines() if line.startswith("PLAN-")]
        check("--waves-plan prints the plan and runs no tests",
              code == 0 and not res and plan[:3] == ["PLAN-WAVE a ", "PLAN-WAVE b continue", "PLAN-WAVE c "]
              and [line.split()[-1] for line in plan[3:]] == [T1, T2, T3, T4], len(plan))
        (cwd / "test_broken.py").write_text("import nothing_here\n", encoding="utf-8")
        code, res, out = full(cwd, "--waves-plan")
        check("--waves-plan also stops like pytest when there are collection errors", code == 2 and not res and "PLAN-" not in out)
        code, res, out = full(project(NOTHING, test_a=PLAIN_A), "--waves-plan")
        plan = [line for line in out.splitlines() if line.startswith("PLAN-")]
        check("--waves-plan runs no tests in a run without configuration either, and says that the run is left alone instead of printing a plan",
              code == 0 and not res and plan == ["PLAN-NONE left alone"], plan)
        code, res, out = full(project(DECLARED, test_a=TEST_A, test_b=TEST_B), "--no-waves", "--waves-plan")
        plan = [line for line in out.splitlines() if line.startswith("PLAN-")]
        check("--waves-plan with --no-waves runs no tests either, and says that pytest-waves is turned off instead of printing a plan",
              code == 0 and not res and plan == ["PLAN-NONE off"], plan)

        # 6. pytest-xdist hooks
        if importlib.util.find_spec("xdist") is None:
            strict = CONFTEST.replace("@pytest.hookimpl(optionalhook=True)\n", "")
            code, got = run(project(DECLARED, conftest=strict, test_a=TEST_A))
            check("without pytest-xdist, its hooks must be implemented with optionalhook for the plugin to load (all runs above do so)", code != 0 and not got)
        else:
            print("pytest-xdist is installed: skipping check 6")

        # 7. A UsageError raised in the run phase
        cwd = project(NOTHING, conftest=RAISE_IN_LOOP, test_a=PLAIN_A)
        code, res, out = full(cwd)
        check("a UsageError raised in the run phase also ends the run with exit code 4; no tests run, and the session-finish hooks are called",
              code == 4 and not res and "ERROR: raised in the run loop" in out and (cwd / "session_finished").exists())

        # 8. pytest behaviors that parallel runs rely on (architecture §2, §3)
        cwd = project(NOTHING, conftest=PARALLEL_BASIS, test_a=PLAIN_A)
        code, res, out = full(cwd, NOT_RUN="test_a1")
        check("a test that is not run because its runtest protocol is intercepted gets no report, and the run passes", code == 0 and res == {A2: "PASSED"}, res)
        code, res, out = full(cwd, NODE_DOWN="1")
        check("a failed collection report issued in the run phase is reported as one error and makes the run fail",
              code == 1 and res == {A1: "PASSED", A2: "PASSED"} and "ERROR gw1" in out, res)

    print("result:", "all checks passed" if ok else "some checks failed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
