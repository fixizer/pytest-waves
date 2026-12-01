#!/usr/bin/env python3
"""순차 실행의 규칙을 시험용 conftest로 확인한다.

사용법
    python verify_order_hook.py

임시 디렉터리에 시험용 conftest와 테스트를 만들고 pytest를 순차 실행해 실행 순서, 결과, 종료
코드를 본다. 모두 맞으면 종료 코드 0으로 끝난다. 시험용 conftest는 README의 공개 인터페이스로
순차 실행만 흉내 낸다. 아키텍처 문서에서 "실행 확인"이라고 적은 것의 근거다. pytest-waves가
생기면 이 확인은 플러그인의 기능 테스트로 옮긴다(미결 목록 9번).

1단계 구현(2026-12-01)부터 1~5번의 규칙은 tests/의 기능 테스트가 플러그인으로 확인한다. 여기의
확인은 지우지 않았다. 1번의 "modifyitems에서 적용하면 --ff가 Wave 순서를 깬다"는 시험용
conftest로만 볼 수 있고, 6~8번은 병렬 실행 단계의 기능 테스트가 생길 때까지 여기서 본다.
시험용 conftest와 설치된 pytest-waves는 같은 옵션을 등록하므로 함께 올라올 수 없다. 그래서
설치된 플러그인은 -p no:waves로 내리고 돌린다.

2단계 구현(2026-12-01)부터 6번과, 7번 가운데 구성 오류는 tests/의 기능 테스트가 플러그인으로
확인한다. tests/는 pytest-xdist가 있는 환경에서 돌리고, 6번은 pytest-xdist를 -p no:xdist로 내린
실행으로 본다. 여기의 6번은 pytest-xdist가 없는 환경에서만 돌아간다.

보는 것
    1. Wave 순서를 수집의 맨 끝에서 적용하면 --ff, --nf 뒤에도 유지된다(미결 목록 5번)
    2. 구성을 쓰지 않은 실행에는 개입하지 않고, 하나라도 쓰면 규칙을 적용한다(개념 4장 첫머리)
    3. 그 규칙의 알려진 대가: 설정을 잃은 프로젝트는 마커를 단 테스트가 선택될 때만 오류가 난다
    4. 실패 처리(개념 5장): 차단된 테스트는 fixture를 준비하기 전에 건너뛰고, 사유에 차단을
       일으킨 Wave를 적는다
    5. 실행 계획(개념 8.1): 어느 상태에서도 테스트를 실행하지 않는다. 끈 상태나 개입하지 않는
       실행이면 계획 대신 그 사실을 알린다(미결 목록 5번)
    6. pytest-xdist의 hook을 구현해도 pytest-xdist 없이 올라온다
    7. 실행 단계에서 낸 UsageError도 수집 단계의 것과 같이 끝난다. 병렬 실행에서 컨트롤러가
       구성 오류와 테스트 목록 불일치를 알리는 자리가 실행 단계이기 때문이다
    8. 병렬 실행이 기대는 pytest의 동작 둘. 실행 절차를 가로채 실행하지 않은 테스트는 보고가
       없다(판정이 없는 테스트). 실행 단계에서 낸 실패한 수집 보고는 실행을 실패로 끝낸다
       (장애 항목이 없는 워커 장애)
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

WAVES = []          # 선언한 Wave. 순서가 실행 순서다
KEEP_GOING = set()  # 실패 후 계속 진행을 지정한 Wave
TABLE = {}          # nodeid -> (Wave, Group). 개입하지 않는 실행이면 비어 있다
FAILED = set()      # 실패로 세는 테스트가 있는 Wave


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
    """개입하지 않는 실행이면 None을, 아니면 Wave 목록과 테스트별 (Wave, Group)을 돌려준다."""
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
    """이 Wave의 차단을 일으킨 Wave. 차단되지 않았으면 None."""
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
        return None  # 수집 오류는 pytest가 중단한다
    if session.config.getoption("no_waves"):
        print("PLAN-NONE off")
    elif not WAVES:  # 개입하는 실행이면 선언한 Wave가 있다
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

# 마커를 쓰지 않은 테스트. b1은 B1_FAIL=1일 때 실패한다.
PLAIN_A = "def test_a1():\n    pass\n\n\ndef test_a2():\n    pass\n"
PLAIN_B = "import os\n\n\ndef test_b1():\n    assert os.environ.get('B1_FAIL') != '1'\n\n\ndef test_b2():\n    pass\n"
GROUP_ONLY = "import pytest\n\n\n@pytest.mark.wave_group('db')\ndef test_a1():\n    pass\n"
BAD_GROUP = "import pytest\n\npytestmark = pytest.mark.wave('web')\n\n\n@pytest.mark.wave_group(by='clas')\ndef test_a1():\n    pass\n"

# 실패 처리용. Wave a, b, c에 한 파일씩 둔다. W1_MODE로 Wave a의 결과를 바꾼다.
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

# 실행 단계의 맨 앞에서 UsageError를 내는 conftest. 세션이 끝날 때 파일을 남긴다.
RAISE_IN_LOOP = '''
import pathlib
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    raise pytest.UsageError("raised in the run loop")


def pytest_sessionfinish(session):
    pathlib.Path(__file__).with_name("session_finished").write_text("")
'''

# 병렬 실행이 기대는 pytest의 동작을 순차 실행으로 보는 conftest.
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
        print("맞음" if expected else "틀림", "-", name, *(["-", got] if got else []))

    with tempfile.TemporaryDirectory() as tmp:

        def project(ini: str, conftest: str = CONFTEST, **files: str) -> Path:
            cwd = Path(tempfile.mkdtemp(dir=tmp))
            (cwd / "pytest.ini").write_text(ini, encoding="utf-8")
            (cwd / "conftest.py").write_text(conftest, encoding="utf-8")
            for name, text in files.items():
                (cwd / f"{name}.py").write_text(text, encoding="utf-8")
            return cwd

        def full(cwd: Path, *args: str, **env: str) -> tuple[int, dict[str, str], str]:
            """pytest를 순차 실행하고 종료 코드, 테스트별 결과(실행 순서대로), 출력을 돌려준다."""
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
            """종료 코드와, 통과하거나 실패한 테스트를 실행 순서대로 돌려준다."""
            code, results, _ = full(cwd, *args, **env)
            return code, [nodeid for nodeid, outcome in results.items() if "PASSED" in outcome or "FAILED" in outcome]

        # 1. 순서를 적용하는 자리(미결 목록 5번)
        cwd = project(DECLARED, test_a=TEST_A, test_b=TEST_B)
        _, got = run(cwd, B1_FAIL="1")
        check("기본 실행은 install 다음 web", got == [A1, B2, A2, B1], " ".join(got))
        _, got = run(cwd, "--ff")
        check("--ff: 수집 끝에서 적용하면 Wave 순서 유지, 실패한 테스트는 web 안에서 먼저", got == [A1, B2, B1, A2], " ".join(got))
        run(cwd, B1_FAIL="1")
        _, got = run(cwd, "--ff", SORT_HOOK="modify")
        check("--ff: modifyitems에서 적용하면 web 테스트가 install보다 먼저 실행됨", got == [B1, A1, B2, A2], " ".join(got))
        run(cwd, B1_FAIL="1")
        _, got = run(cwd, "--nf")
        check("--nf: 수집 끝에서 적용하면 Wave 순서 유지", set(got[:2]) == {A1, B2} and set(got[2:]) == {A2, B1}, " ".join(got))

        # 2. 구성을 쓰지 않은 실행(개념 4장 첫머리)
        cwd = project(NOTHING, test_a=PLAIN_A, test_b=PLAIN_B)
        run(cwd, B1_FAIL="1")
        _, plain = run(cwd, "--ff", "--noconftest")
        run(cwd, B1_FAIL="1")
        code, got = run(cwd, "--ff")
        check("구성이 없으면 개입하지 않는다: 순서가 conftest 없는 pytest와 같다", code == 0 and got == plain == [B1, A1, A2, B2], " ".join(got))
        cwd = project("[pytest]\nwaves = main\nwaves_default = main\n", test_a=PLAIN_A, test_b=PLAIN_B)
        run(cwd, B1_FAIL="1")
        code, got = run(cwd, "--ff")
        check("같은 테스트라도 Wave를 선언하면 개입한다: 모듈 단위로 묶인다", code == 0 and got == [B1, B2, A1, A2], " ".join(got))

        code, got = run(project(NOTHING, test_a=TEST_A))
        check("선언 없이 wave 마커를 쓰면 오류이고 테스트를 실행하지 않는다", code == 4 and not got)
        code, got = run(project(NOTHING, test_a=GROUP_ONLY))
        check("선언 없이 wave_group 마커만 써도 오류다", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves_default = web\n", test_a=PLAIN_A))
        check("waves 없이 waves_default만 써도 오류다", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves_continue_on_failure = web\n", test_a=PLAIN_A))
        check("waves 없이 waves_continue_on_failure만 써도 오류다", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves = install web\n", test_a=PLAIN_A))
        check("waves만 선언하고 기본 Wave가 없으면 Wave 없는 테스트는 오류다", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves = install web\nwaves_continue_on_failure = wbe\n", test_a=TEST_A.replace("def test_a2", "@pytest.mark.wave('web')\ndef test_a2")))
        check("waves_continue_on_failure에 선언하지 않은 이름을 쓰면 오류다", code == 4 and not got)
        code, got = run(project("[pytest]\nwaves = install web install\nwaves_default = web\n", test_a=TEST_A))
        check("waves에 같은 이름을 두 번 선언하면 오류다", code == 4 and not got)
        code, got = run(project(DECLARED, test_a=BAD_GROUP))
        check("wave_group의 형식이 틀리면 오류다", code == 4 and not got)
        code, got = run(project(NOTHING, test_a=TEST_A), "--no-waves")
        check("--no-waves면 선언 없이 마커를 써도 오류 없이 실행한다", code == 0 and got == [A1, A2], " ".join(got))

        # 3. 알려진 대가: 설정을 잃은 프로젝트
        lost = project(NOTHING, test_a=TEST_A, test_b=PLAIN_B)
        code, got = run(lost)
        check("설정을 잃어도 마커를 단 테스트가 선택되면 오류다", code == 4 and not got)
        code, got = run(lost, "test_b.py")
        check("알려진 대가: 마커 없는 파일만 고르면 오류 없이 실행된다", code == 0 and got == [B1, B2], " ".join(got))
        code, got = run(lost, "-k", "not test_a1")
        check("알려진 대가: 마커를 단 테스트를 -k로 빼도 오류 없이 실행된다", code == 0 and got == [A2, B1, B2], " ".join(got))

        # 4. 실패 처리(개념 5장)
        def waves_project(extra: str = "") -> Path:
            return project(ABC + extra, test_w1=TEST_W1, test_w2=TEST_W2, test_w3=TEST_W3)

        cwd = waves_project()
        code, res, out = full(cwd, W1_MODE="fail")
        check("실패한 Wave는 끝까지 실행하고, 뒤 Wave는 모두 건너뜀으로 보고한다",
              code == 1 and res == {T1: "FAILED", T2: "PASSED", T3: "SKIPPED", T4: "SKIPPED"}, res)
        check("연쇄 차단의 사유에는 차단을 일으킨 Wave를 적는다",
              "wave 'b' is blocked: wave 'a' failed" in out and "wave 'c' is blocked: wave 'a' failed" in out)
        check("차단된 테스트는 fixture를 준비하기 전에 건너뛴다", not (cwd / "fixture_ran").exists())
        cwd = waves_project("waves_continue_on_failure = a\n")
        code, res, out = full(cwd, W1_MODE="fail")
        check("실패 후 계속 진행을 지정하면 뒤 Wave를 실행하고 종료 코드는 실패로 남는다",
              code == 1 and res == {T1: "FAILED", T2: "PASSED", T3: "PASSED", T4: "PASSED"}, res)
        code, res, out = full(cwd, W1_MODE="fail", W2_FAIL="1")
        check("계속 진행한 뒤 다른 Wave가 실패하면 그 Wave가 차단을 일으킨 Wave다",
              res.get(T4) == "SKIPPED" and "wave 'c' is blocked: wave 'b' failed" in out, res)
        code, res, out = full(waves_project("waves_continue_on_failure = b\n"), W1_MODE="fail")
        check("차단된 Wave에 지정한 계속 진행은 효과가 없다", res.get(T3) == res.get(T4) == "SKIPPED", res)
        code, res, out = full(waves_project(), W1_MODE="teardown_error")
        check("teardown 오류도 실패로 센다", res.get(T3) == res.get(T4) == "SKIPPED", res)
        code, res, out = full(waves_project(), W1_MODE="skip")
        check("건너뜀은 실패로 세지 않는다", res.get(T3) == res.get(T4) == "PASSED", res)
        code, res, out = full(waves_project(), W1_MODE="xfail")
        check("예상된 실패는 실패로 세지 않는다", res.get(T3) == res.get(T4) == "PASSED", res)
        code, res, out = full(waves_project(), "-k", "not test_1 and not test_2", W1_MODE="fail")
        check("선택된 테스트가 없는 Wave는 통과로 본다", res == {T3: "PASSED", T4: "PASSED"}, res)
        code, res, out = full(waves_project(), "-x", W1_MODE="fail")
        check("-x로 멈추면 실행되지 않은 테스트는 결과를 남기지 않는다", res == {T1: "FAILED"}, res)

        # 5. 실행 계획(개념 8.1)
        cwd = waves_project("waves_continue_on_failure = b\n")
        code, res, out = full(cwd, "--waves-plan", W1_MODE="fail")
        plan = [line for line in out.splitlines() if line.startswith("PLAN-")]
        check("--waves-plan은 계획을 출력하고 테스트를 실행하지 않는다",
              code == 0 and not res and plan[:3] == ["PLAN-WAVE a ", "PLAN-WAVE b continue", "PLAN-WAVE c "]
              and [line.split()[-1] for line in plan[3:]] == [T1, T2, T3, T4], len(plan))
        (cwd / "test_broken.py").write_text("import nothing_here\n", encoding="utf-8")
        code, res, out = full(cwd, "--waves-plan")
        check("--waves-plan도 수집 오류가 있으면 pytest처럼 중단한다", code == 2 and not res and "PLAN-" not in out)
        code, res, out = full(project(NOTHING, test_a=PLAIN_A), "--waves-plan")
        plan = [line for line in out.splitlines() if line.startswith("PLAN-")]
        check("--waves-plan은 구성이 없는 실행에서도 테스트를 실행하지 않고, 계획 대신 개입하지 않는 실행이라고 알린다",
              code == 0 and not res and plan == ["PLAN-NONE left alone"], plan)
        code, res, out = full(project(DECLARED, test_a=TEST_A, test_b=TEST_B), "--no-waves", "--waves-plan")
        plan = [line for line in out.splitlines() if line.startswith("PLAN-")]
        check("--waves-plan은 --no-waves와 함께 줘도 테스트를 실행하지 않고, 계획 대신 끈 상태라고 알린다",
              code == 0 and not res and plan == ["PLAN-NONE off"], plan)

        # 6. pytest-xdist의 hook
        if importlib.util.find_spec("xdist") is None:
            strict = CONFTEST.replace("@pytest.hookimpl(optionalhook=True)\n", "")
            code, got = run(project(DECLARED, conftest=strict, test_a=TEST_A))
            check("pytest-xdist가 없으면 그 hook은 optionalhook으로 구현해야 올라온다(위 실행은 모두 그렇게 했다)", code != 0 and not got)
        else:
            print("pytest-xdist가 설치돼 있어 6번을 건너뛴다")

        # 7. 실행 단계에서 낸 UsageError
        cwd = project(NOTHING, conftest=RAISE_IN_LOOP, test_a=PLAIN_A)
        code, res, out = full(cwd)
        check("실행 단계에서 낸 UsageError도 종료 코드 4로 끝나고, 테스트를 실행하지 않으며, 세션 종료 hook이 불린다",
              code == 4 and not res and "ERROR: raised in the run loop" in out and (cwd / "session_finished").exists())

        # 8. 병렬 실행이 기대는 pytest의 동작(아키텍처 2절, 3절)
        cwd = project(NOTHING, conftest=PARALLEL_BASIS, test_a=PLAIN_A)
        code, res, out = full(cwd, NOT_RUN="test_a1")
        check("실행 절차를 가로채 실행하지 않은 테스트는 보고가 없고, 실행은 통과로 끝난다", code == 0 and res == {A2: "PASSED"}, res)
        code, res, out = full(cwd, NODE_DOWN="1")
        check("실행 단계에서 낸 실패한 수집 보고는 오류 하나로 보고되고 실행을 실패로 끝낸다",
              code == 1 and res == {A1: "PASSED", A2: "PASSED"} and "ERROR gw1" in out, res)

    print("결과:", "모두 맞음" if ok else "틀린 것이 있음")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
