#!/usr/bin/env python3
"""Run the experiments behind the decision on stopping a group (open item 17).

Usage
    python group_stop_evidence.py [REPEAT] [CASE]

The script writes each case, a small pytest project, to a temporary directory
and runs it once sequentially and REPEAT times (default 5) with -n 2.  It
compares the outcome and the skip reason of every test, read from pytest's
JUnit XML, between the sequential run and each parallel run, and says for
each case whether it behaved as open item 17 records: "same" (every parallel
run gave the sequential result) or "differs" (every parallel run differed
from it).  It exits with status 1 if a case did not behave as recorded.  With
CASE, it runs only the cases whose names start with CASE, such as C5.

It needs pytest-waves, pytest-xdist and pytest-dependency in the environment
that runs it: the test environment of plan section 6 with pytest-dependency
added (pip install pytest-dependency), or an environment of its own.  The
environment of a full mutation check does not get pytest-dependency, since
every run of its tests would load the plugin (plan section 6).  The script
takes about 80 seconds.  It is the record of the evidence for the decision,
not a check of the code: it is not among the checks that CLAUDE.md lists for
every change, and CI does not run it (plan section 6).

The cases try the two ways of stopping a group without pytest-waves doing it:
a conftest hook adapted from pytest's recipe "Incremental testing - test
steps" (pytest 9.2.0, doc/en/example/simple.rst), which skips the later tests
of a key after the first failed report of that key, and pytest-dependency.
C1 to C4 keep each chain inside one group.  C5 runs a named group that spans
two modules, and the same name in a later wave, with three keys.  C6 runs the
named group with pytest-dependency, C7 the key that resolves the group as
pytest-waves does over all of these.  S1 and S2 cross a group on purpose.

Which worker runs which group in a parallel run is fixed by the scheduler's
start rule (architecture section 2, Scheduler): every worker first receives a
test to run, and a worker for which the current wave has no group left parks
on the first group of the next wave.  So in C5 the second worker parks on the
group of wave b before any test runs, and in S1 and S2 the groups of wave a
go to different workers.  The cases that differ do so in every run.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import textwrap
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

# The recipe: pytest's "Incremental testing - test steps", changed to count a report as failed
# as pytest-waves counts failures (report.failed) and to skip the later tests instead of
# reporting them as xfail.  {key} defines _key(item).
RECIPE = '''
import pytest

_failed = {{}}


def pytest_configure(config):
    config.addinivalue_line("markers", "incremental: skip the rest of a chain after a failure")


{key}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed and item.get_closest_marker("incremental") is not None:
        _failed.setdefault(_key(item), item.nodeid)
    return report


def pytest_runtest_setup(item):
    if item.get_closest_marker("incremental") is not None:
        failed = _failed.get(_key(item))
        if failed is not None:
            pytest.skip(f"previous test failed ({{failed}})")
'''

KEY_MODULE = '''
def _key(item):
    return item.nodeid.split("::", 1)[0]
'''

# The group as the README describes it (the closest wave_group marker: a name, or by module,
# class or function), without the wave.
KEY_README = '''
def _group(item):
    marker = item.get_closest_marker("wave_group")
    if marker is not None and marker.args:
        return ("name", marker.args[0])
    by = marker.kwargs.get("by", "module") if marker is not None else "module"
    if by == "function":
        return ("function", item.parent.nodeid + "::" + getattr(item, "originalname", item.name))
    if by == "class":
        cls = item.getparent(pytest.Class)
        if cls is not None:
            return ("class", cls.nodeid)
    return ("module", item.nodeid.split("::", 1)[0])


def _key(item):
    return _group(item)
'''

# The group with its wave (the closest wave marker, or waves_default): the classification reimplemented.
KEY_FULL = KEY_README.replace(
    "def _key(item):\n    return _group(item)",
    '''def _wave(item):
    marker = item.get_closest_marker("wave")
    return marker.args[0] if marker is not None else item.config.getini("waves_default")


def _key(item):
    return (_wave(item),) + _group(item)''',
)

# The key of pytest's recipe: the class.
KEY_CLASS = '''
def _key(item):
    return str(item.cls)
'''

INI_A = "[pytest]\nwaves = a\nwaves_default = a\n"
INI_AB_CONTINUE = "[pytest]\nwaves = a b\nwaves_default = a\nwaves_continue_on_failure = a\n"
INI_AB_BLOCK = "[pytest]\nwaves = a b\nwaves_default = a\n"

M1 = '''
import pytest

pytestmark = pytest.mark.incremental


def test_1():
    pass


def test_2():
    assert False, "step 2 fails"


def test_3():
    pass


def test_4():
    pass
'''

M2 = '''
import pytest

pytestmark = pytest.mark.incremental


def test_1():
    assert False, "step 1 fails"


def test_2():
    pass
'''

M3_CONTROL = '''
def test_1():
    pass


def test_2():
    assert False, "independent failure"


def test_3():
    pass
'''

C_CLASSES = '''
import pytest

pytestmark = [pytest.mark.wave_group(by="class"), pytest.mark.incremental]


class TestA:
    def test_1(self):
        pass

    def test_2(self):
        assert False, "A step 2 fails"

    def test_3(self):
        pass


class TestB:
    def test_1(self):
        assert False, "B step 1 fails"

    def test_2(self):
        pass


class TestC:
    def test_1(self):
        pass

    def test_2(self):
        pass


def test_free_1():
    assert False, "free step 1 fails"


def test_free_2():
    pass
'''

C2_CLASS = '''
import pytest

pytestmark = [pytest.mark.wave_group(by="class"), pytest.mark.incremental]


class TestD:
    def test_1(self):
        pass

    def test_2(self):
        pass
'''

D1 = '''
import pytest


@pytest.mark.dependency()
def test_1():
    pass


@pytest.mark.dependency(depends=["test_1"])
def test_2():
    assert False, "step 2 fails"


@pytest.mark.dependency(depends=["test_2"])
def test_3():
    pass


@pytest.mark.dependency(depends=["test_3"])
def test_4():
    pass
'''

D2 = '''
import pytest


@pytest.mark.dependency()
def test_1():
    assert False, "step 1 fails"


@pytest.mark.dependency(depends=["test_1"])
def test_2():
    pass
'''

D3_CONTROL = '''
import pytest


@pytest.mark.dependency()
def test_1():
    pass


@pytest.mark.dependency(depends=["test_1"])
def test_2():
    pass
'''

DC_CLASSES = '''
import pytest

pytestmark = pytest.mark.wave_group(by="class")


class TestA:
    @pytest.mark.dependency()
    def test_1(self):
        pass

    @pytest.mark.dependency(depends=["test_1"], scope="class")
    def test_2(self):
        assert False, "A step 2 fails"

    @pytest.mark.dependency(depends=["test_2"], scope="class")
    def test_3(self):
        pass


class TestB:
    @pytest.mark.dependency()
    def test_1(self):
        assert False, "B step 1 fails"

    @pytest.mark.dependency(depends=["test_1"], scope="class")
    def test_2(self):
        pass


class TestC:
    @pytest.mark.dependency()
    def test_1(self):
        pass

    @pytest.mark.dependency(depends=["test_1"], scope="class")
    def test_2(self):
        pass
'''

N1 = '''
import pytest

pytestmark = [pytest.mark.wave_group("chain"), pytest.mark.incremental]


def test_1():
    pass


def test_2():
    assert False, "chain step 2 fails"
'''

N2 = '''
import pytest

pytestmark = [pytest.mark.wave_group("chain"), pytest.mark.incremental]


def test_3():
    pass


def test_4():
    pass
'''

N3_WAVE_B = '''
import pytest

pytestmark = [pytest.mark.wave("b"), pytest.mark.wave_group("chain"), pytest.mark.incremental]


def test_5():
    pass


def test_6():
    pass
'''

X_PLAIN = '''
def test_x1():
    pass


def test_x2():
    pass
'''

Y_WAVE_B = '''
import pytest

pytestmark = pytest.mark.wave("b")


def test_y1():
    pass


def test_y2():
    pass
'''

BM_WAVE_B = '''
import pytest

pytestmark = [pytest.mark.wave("b"), pytest.mark.incremental]


def test_1():
    assert False, "wave b step 1 fails"


def test_2():
    pass
'''

DN1 = '''
import pytest

pytestmark = pytest.mark.wave_group("chain")


@pytest.mark.dependency()
def test_1():
    pass


@pytest.mark.dependency(depends=["test_n1.py::test_1"], scope="session")
def test_2():
    assert False, "chain step 2 fails"
'''

DN2 = '''
import pytest

pytestmark = pytest.mark.wave_group("chain")


@pytest.mark.dependency(depends=["test_n1.py::test_2"], scope="session")
def test_3():
    pass


@pytest.mark.dependency(depends=["test_n2.py::test_3"], scope="session")
def test_4():
    pass
'''

P1 = '''
import pytest


@pytest.mark.dependency()
def test_1():
    pass
'''

P2 = '''
import pytest


@pytest.mark.dependency(depends=["test_p1.py::test_1"], scope="session")
def test_2():
    pass
'''

S_FUNCTION_GROUPS = '''
import pytest

pytestmark = [pytest.mark.wave_group(by="function"), pytest.mark.incremental]


class TestA:
    def test_1(self):
        assert False, "step 1 fails"

    def test_2(self):
        pass

    def test_3(self):
        pass
'''


def recipe(key: str) -> str:
    return RECIPE.format(key=key.strip())


# Wave a holds a single group, the named group "chain", so the second worker parks on wave b.
NAMED = {"test_n1.py": N1, "test_n2.py": N2, "test_n3.py": N3_WAVE_B, "test_y.py": Y_WAVE_B}

COMBINED = {
    "test_m1.py": M1, "test_m2.py": M2, "test_m3.py": M3_CONTROL, "test_c.py": C_CLASSES,
    "test_n1.py": N1, "test_n2.py": N2, "test_n3.py": N3_WAVE_B, "test_y.py": Y_WAVE_B,
    "test_bm.py": BM_WAVE_B,
}

#: name: (expected comparison of -n 2 with the sequential run, files of the project)
CASES: dict[str, tuple[str, dict[str, str]]] = {
    "C1 recipe, module groups, key as the README describes groups": ("same", {
        "pytest.ini": INI_A, "conftest.py": recipe(KEY_README),
        "test_m1.py": M1, "test_m2.py": M2, "test_m3.py": M3_CONTROL,
    }),
    "C2 recipe, by=class, key as the README describes groups": ("same", {
        "pytest.ini": INI_A, "conftest.py": recipe(KEY_README),
        "test_c.py": C_CLASSES, "test_c2.py": C2_CLASS,
    }),
    "C3 pytest-dependency, module groups": ("same", {
        "pytest.ini": INI_A, "test_d1.py": D1, "test_d2.py": D2, "test_d3.py": D3_CONTROL,
    }),
    "C4 pytest-dependency, by=class, scope=class": ("same", {
        "pytest.ini": INI_A, "test_dc.py": DC_CLASSES,
    }),
    "C5a named group across two modules, key: the module": ("same", {
        "pytest.ini": INI_AB_CONTINUE, "conftest.py": recipe(KEY_MODULE), **NAMED,
    }),
    "C5b named group across two modules, key: the name only": ("differs", {
        "pytest.ini": INI_AB_CONTINUE, "conftest.py": recipe(KEY_README), **NAMED,
    }),
    "C5c named group across two modules, key: the wave and the name": ("same", {
        "pytest.ini": INI_AB_CONTINUE, "conftest.py": recipe(KEY_FULL), **NAMED,
    }),
    "C6 pytest-dependency, named group across two modules, scope=session": ("same", {
        "pytest.ini": INI_AB_CONTINUE,
        "test_n1.py": DN1, "test_n2.py": DN2, "test_x.py": X_PLAIN, "test_y.py": Y_WAVE_B,
    }),
    "C7a key: the wave and the group, combined, wave b runs": ("same", {
        "pytest.ini": INI_AB_CONTINUE, "conftest.py": recipe(KEY_FULL), **COMBINED,
    }),
    "C7b key: the wave and the group, combined, wave b blocked": ("same", {
        "pytest.ini": INI_AB_BLOCK, "conftest.py": recipe(KEY_FULL), **COMBINED,
    }),
    "S1 recipe's key (the class) with by=function": ("differs", {
        "pytest.ini": INI_A, "conftest.py": recipe(KEY_CLASS), "test_s.py": S_FUNCTION_GROUPS,
    }),
    "S2 pytest-dependency across two module groups, the dependency passes": ("differs", {
        "pytest.ini": INI_A, "test_p1.py": P1, "test_p2.py": P2,
    }),
}

WORKER_LINE = re.compile(r"^\[(gw\d+)\] \[\s*\d+%\] (\w+) (\S+)")


def nodeid(classname: str, name: str) -> str:
    parts = classname.split(".")
    return "::".join([parts[0] + ".py", *parts[1:], name])


def outcomes(xml: Path) -> dict[str, str]:
    """The outcome of every test in a JUnit XML file, with the reason of a skip."""
    result = {}
    for case in ET.parse(xml).getroot().iter("testcase"):
        value = "passed"
        for child in case:
            if child.tag == "skipped":
                value = f"skipped: {child.get('message')}"
            elif child.tag in ("failure", "error"):
                value = "failed" if child.tag == "failure" else "error"
        result[nodeid(case.get("classname"), case.get("name"))] = value
    return result


def run(directory: Path, xml: Path, parallel: bool) -> tuple[int, dict[str, str], dict[str, str]]:
    """Run pytest in the project; return the exit code, the outcomes and, with -n 2, the worker of each test."""
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--junitxml", str(xml)]
    command += ["-n", "2", "-v"] if parallel else ["-q"]
    done = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=120)
    if not xml.exists():
        print(done.stdout[-3000:], done.stderr[-3000:], sep="\n")
        raise SystemExit(f"no JUnit XML for {directory}")
    workers = {m.group(3): m.group(1) for m in map(WORKER_LINE.match, done.stdout.splitlines()) if m}
    return done.returncode, outcomes(xml), workers


def main(argv: list[str]) -> int:
    repeat = int(argv[1]) if len(argv) > 1 else 5
    only = argv[2] if len(argv) > 2 else ""
    for module in ("xdist", "pytest_dependency", "pytest_waves"):
        try:
            __import__(module)
        except ImportError:
            print(f"{module} is not installed; see the docstring of this script")
            return 2
    not_as_recorded = []
    with tempfile.TemporaryDirectory() as base:
        for number, (name, (expected, files)) in enumerate(CASES.items()):
            if only and not name.startswith(only):
                continue
            directory = Path(base) / f"case{number}"
            directory.mkdir()
            for filename, text in files.items():
                (directory / filename).write_text(textwrap.dedent(text).lstrip())
            seq_code, seq, _ = run(directory, directory / "seq.xml", parallel=False)
            par_runs = [run(directory, directory / f"par{i}.xml", parallel=True) for i in range(repeat)]
            print(f"\n== {name} ==")
            print(f"exit codes: sequential {seq_code}; -n 2: {[code for code, _, _ in par_runs]}")
            width = max(len(test) for test in seq)
            differing_runs = sum(outcome != seq for _, outcome, _ in par_runs)
            for test, value in seq.items():
                par_values = Counter(outcome.get(test, "missing") for _, outcome, _ in par_runs)
                workers = Counter(worker.get(test, "?") for _, _, worker in par_runs)
                par_text = "same" if set(par_values) == {value} else "; ".join(f"{n}x {v}" for v, n in par_values.items())
                where = ", ".join(f"{w} {n}x" for w, n in sorted(workers.items()))
                print(f"  {test:<{width}}  sequential: {value:<62}  -n 2: {par_text}  [{where}]")
            got = "same" if differing_runs == 0 else "differs" if differing_runs == repeat else "mixed"
            verdict = "as recorded" if got == expected else f"NOT as recorded (recorded: {expected})"
            print(f"  => -n 2 {got} ({differing_runs} of {repeat} runs differ from the sequential run): {verdict}")
            if got != expected:
                not_as_recorded.append(name)
    print("\ncases not as recorded:", not_as_recorded or "none")
    return 1 if not_as_recorded else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
