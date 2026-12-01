#!/usr/bin/env python3
"""공개 인터페이스의 이름과 설정 읽기, README의 예를 pytest로 확인한다.

사용법
    python verify_interface.py [README 경로]

임시 디렉터리에 공개 인터페이스의 설정 키, 마커, 옵션만 등록하는 시험용 플러그인을 만들고,
설치된 플러그인처럼 진입점 이름 waves로 올려 pytest를 돌린다. 모두 맞으면 종료 코드 0으로
끝난다. 2026-12-01에 확정한 공개 인터페이스(README)의 근거다. README 경로를 생략하면
저장소 루트(이 스크립트의 두 단계 위)의 README.md를 본다. README가 없으면 틀린 것으로 센다
(저장소를 하나로 합치기 전에는 없으면 건너뛰었다). pytest의 출력 문구가
판마다 달라질 수 있어 되도록 종료 코드로 판정한다. pytest-waves가 생기면 이 확인은
플러그인의 기능 테스트로 옮긴다(미결 목록 9번).

pytest-waves가 설치된 환경에서도 시험용 플러그인을 본다(2026-12-01, 1단계 구현 뒤). 시험용
플러그인의 디렉터리가 경로의 앞에 있어 진입점 이름 waves로 먼저 올라오고, 같은 이름의 설치된
플러그인은 올라오지 않는다. 플러그인 없는 pytest를 볼 때는 -p no:waves로 내린다.

보는 것
    1. pytest에 같은 이름의 옵션, 마커, 설정 키가 없다(pytest-xdist가 설치돼 있으면 함께 본다)
    2. 설정 키 셋이 pytest가 읽는 설정 파일 어디에서나 같은 값으로 읽힌다
    3. 끄는 옵션을 따로 두는 근거: 플러그인을 쓰는 프로젝트에서 --no-waves는 그대로
       실행되고, pytest의 -p no:waves는 마커와 설정 키가 경고나 오류가 된다
    4. --waves-plan을 공개 hook만으로 테스트를 실행하지 않고 끝내게 만들 수 있다
    5. README가 80줄 이내이고, 공개 이름 일곱 개를 모두 적었으며, README의 설정 예와
       테스트 예가 strict 옵션에서 그대로 읽힌다
    6. 이 스크립트와 같은 디렉터리의 설계 문서(pytest-waves-*.md)가 쓰는 설정 키, 마커,
       옵션 이름이 모두 공개 이름이다
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

STUB = '''
import pytest


def pytest_addoption(parser):
    group = parser.getgroup("waves")
    group.addoption("--waves-plan", action="store_true", default=False, help="print the wave plan")
    group.addoption("--no-waves", action="store_true", default=False, help="turn pytest-waves off")
    parser.addini("waves", "wave names in run order", type="args", default=[])
    parser.addini("waves_default", "wave of tests without a wave marker", type="string", default="")
    parser.addini("waves_continue_on_failure", "waves that do not block the next wave", type="args", default=[])


def pytest_configure(config):
    config.addinivalue_line("markers", "wave(name): put the test in a wave")
    config.addinivalue_line("markers", "wave_group(name=None, *, by=None): put the test in a group")


def pytest_report_header(config):
    return ["STUB waves=%r default=%r continue=%r" % (
        config.getini("waves"), config.getini("waves_default"), config.getini("waves_continue_on_failure"))]


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    if session.config.getoption("waves_plan"):
        print("STUB plan")
        return True
'''

TEST_WITH_WAVES = '''
import pytest

pytestmark = pytest.mark.wave("install")


@pytest.mark.wave_group(by="class")
class TestA:
    def test_1(self):
        pass


@pytest.mark.wave("web")
@pytest.mark.wave_group("db")
def test_2():
    pass
'''

TEST_PLAIN = '''
def test_plain():
    pass
'''

INI = "waves = install web cleanup\nwaves_default = web\nwaves_continue_on_failure = web\n"
INI_LINES = "waves =\n    install\n    web\n    cleanup\nwaves_default = web\nwaves_continue_on_failure = web\n"
TOML_LIST = 'waves = ["install", "web", "cleanup"]\nwaves_default = "web"\nwaves_continue_on_failure = ["web"]\n'
TOML_STR = 'waves = "install web cleanup"\nwaves_default = "web"\nwaves_continue_on_failure = "web"\n'

CONFIG_FILES = [
    ("pytest.ini", "pytest.ini", "[pytest]\n" + INI),
    ("pytest.ini, 한 줄에 하나씩", "pytest.ini", "[pytest]\n" + INI_LINES),
    ("tox.ini", "tox.ini", "[pytest]\n" + INI),
    ("setup.cfg", "setup.cfg", "[tool:pytest]\n" + INI),
    ("pyproject.toml [tool.pytest], 목록", "pyproject.toml", "[tool.pytest]\n" + TOML_LIST),
    ("pyproject.toml [tool.pytest.ini_options], 목록", "pyproject.toml", "[tool.pytest.ini_options]\n" + TOML_LIST),
    ("pyproject.toml [tool.pytest.ini_options], 문자열", "pyproject.toml", "[tool.pytest.ini_options]\n" + TOML_STR),
    ("pytest.toml, 목록", "pytest.toml", "[pytest]\n" + TOML_LIST),
]
EXPECTED = "STUB waves=['install', 'web', 'cleanup'] default='web' continue=['web']"
PUBLIC_NAMES = (
    "waves", "waves_default", "waves_continue_on_failure", "wave(", "wave_group(",
    "--waves-plan", "--no-waves",
)


def main(argv: list[str]) -> int:
    readme = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2] / "README.md"
    ok = True

    def check(name: str, expected: bool) -> None:
        nonlocal ok
        ok = ok and expected
        print("맞음" if expected else "틀림", "-", name)

    with tempfile.TemporaryDirectory() as tmp:
        # 설치된 플러그인처럼 진입점 이름 waves로 올라오게 한다.
        plugin_dir = Path(tmp) / "plugin"
        dist_info = plugin_dir / "pytest_waves_stub-0.dist-info"
        dist_info.mkdir(parents=True)
        (plugin_dir / "stubwaves.py").write_text(STUB, encoding="utf-8")
        (dist_info / "METADATA").write_text("Metadata-Version: 2.1\nName: pytest-waves-stub\nVersion: 0\n", encoding="utf-8")
        (dist_info / "entry_points.txt").write_text("[pytest11]\nwaves = stubwaves\n", encoding="utf-8")
        absent = dict(os.environ)
        installed = {**os.environ, "PYTHONPATH": str(plugin_dir)}

        def project(test_text: str, config_name: str = "pytest.ini", config_text: str = "[pytest]\n") -> Path:
            cwd = Path(tempfile.mkdtemp(dir=tmp))
            (cwd / config_name).write_text(config_text, encoding="utf-8")
            (cwd / "test_x.py").write_text(test_text, encoding="utf-8")
            return cwd

        def run(env: dict[str, str], cwd: Path, *args: str) -> tuple[int, str]:
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
                cwd=cwd, env=env, capture_output=True, text=True,
            )
            return done.returncode, done.stdout + done.stderr

        # 1. 이름이 겹치지 않는다
        xdist = importlib.util.find_spec("xdist") is not None
        print("pytest-xdist:", "설치돼 있어 함께 본다" if xdist else "설치돼 있지 않아 pytest만 본다")
        plain = project(TEST_PLAIN)
        for option in ("--help", "--markers"):
            code, out = run(absent, plain, "-p", "no:waves", option)
            check(f"플러그인 없는 pytest {option}에 wave라는 이름이 없다", code == 0 and "wave" not in out.lower())
        code, out = run(installed, plain, "--help")
        names = ("--waves-plan", "--no-waves", "waves (args)", "waves_default (string)", "waves_continue_on_failure (args)")
        check("옵션 둘과 설정 키 셋이 충돌 없이 등록된다", code == 0 and all(name in out for name in names))
        code, out = run(installed, plain, "--markers")
        check("마커 둘이 등록된다", code == 0 and "@pytest.mark.wave(name)" in out and "@pytest.mark.wave_group(" in out)

        # 2. 설정 파일마다 같은 값으로 읽힌다
        for name, config_name, config_text in CONFIG_FILES:
            code, out = run(installed, project(TEST_WITH_WAVES, config_name, config_text))
            check(f"{name}에서 읽힌다", code == 0 and EXPECTED in out)
        code, out = run(installed, project(TEST_WITH_WAVES, "pyproject.toml", "[tool.pytest]\n" + TOML_STR))
        check("pyproject.toml [tool.pytest]에 문자열로 쓰면 pytest가 받지 않는다(목록으로 써야 한다)",
              code != 0 and EXPECTED not in out)

        # 3. 끄는 옵션을 따로 두는 근거
        using = project(TEST_WITH_WAVES, "pytest.ini", "[pytest]\n" + INI)
        code, out = run(installed, using, "--no-waves")
        check("쓰는 프로젝트: --no-waves는 경고 없이 실행된다", code == 0 and "warning" not in out.lower())
        code, out = run(installed, using, "-p", "no:waves")
        check("쓰는 프로젝트: -p no:waves는 설정 키와 마커가 경고가 된다",
              code == 0 and "PytestConfigWarning" in out and "PytestUnknownMarkWarning" in out)
        code, out = run(installed, using, "-p", "no:waves", "--strict-markers")
        check("쓰는 프로젝트: -p no:waves에 --strict-markers면 오류로 끝난다", code != 0)
        code, out = run(installed, using, "-p", "no:waves", "--strict-config")
        check("쓰는 프로젝트: -p no:waves에 --strict-config면 오류로 끝난다", code != 0)

        # 4. --waves-plan
        code, out = run(installed, using, "--waves-plan")
        check("--waves-plan: 테스트를 실행하지 않고 종료 코드 0으로 끝나게 만들 수 있다",
              code == 0 and "STUB plan" in out and "passed" not in out)

        # 5. README
        check(f"README가 있다({readme})", readme.is_file())
        if readme.is_file():
            text = readme.read_text(encoding="utf-8")
            check("README가 80줄 이내다", len(text.splitlines()) <= 80)
            check("README에 공개 이름 일곱 개가 모두 있다", all(name in text for name in PUBLIC_NAMES))
            blocks = dict(reversed(re.findall(r"```(toml|python)\n(.*?)```", text, flags=re.S)))
            example = project(blocks.get("python", ""), "pyproject.toml", blocks.get("toml", ""))
            code, out = run(installed, example, "--strict-markers", "--strict-config")
            check("README의 설정 예와 테스트 예가 strict 옵션에서 그대로 읽힌다",
                  code == 0 and "STUB waves=[\'" in out and "warning" not in out.lower())

    # 6. 설계 문서가 쓰는 이름
    allowed = {"waves_default", "waves_continue_on_failure", "wave_group", "--waves-plan", "--no-waves"}
    for doc in sorted(Path(__file__).parent.glob("pytest-waves-*.md")):
        used = set(re.findall(r"(?<![\w-])(waves?_[a-z_]+|--[a-z-]*wave[a-z-]*)", doc.read_text(encoding="utf-8")))
        check(f"{doc.name}이 쓰는 이름이 모두 공개 이름이다", used <= allowed)

    print("결과:", "모두 맞음" if ok else "틀린 것이 있음")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
