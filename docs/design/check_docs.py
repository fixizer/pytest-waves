#!/usr/bin/env python3
"""pytest-waves 문서의 참조와 인용을 점검한다.

사용법
    python check_docs.py [개념 문서] [미결 목록] [그 밖의 문서 ...]

인자를 생략하면 이 스크립트와 같은 디렉터리의 pytest-waves-concept.md와
pytest-waves-architecture-open-items.md를 본다. 그 밖의 문서를 생략하면 개념 문서와 같은
디렉터리의 다른 pytest-waves-*.md를 모두 본다. 문제가 있으면 종료 코드 1로 끝난다.

보는 것
    1. 개념 문서 안의 절 참조(예: "(5.2)", "7.1에 따라", "5장")가 실제 절을 가리키는가
    2. 미결 목록의 "개념 X.Y", "N장 원칙 M", "N번" 참조가 실제 절, 원칙, 항목을 가리키는가
    3. 미결 목록이 개념 문서에서 따온 인용(개념 X.Y의 "...")이 개념 문서에 그대로 있는가
    4. 그 밖의 문서의 "개념 X.Y", "미결 N번", "미결 목록 N번" 참조와 인용이 맞는가

내용이 서로 맞는지는 이 스크립트로 볼 수 없다. 사람이 읽어 확인한다.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SECTION = r"\d{1,2}\.\d{1,2}"
CHAPTER = r"\d{1,2}장(?: 원칙 \d{1,2})?"
REF = rf"(?:{SECTION}|{CHAPTER})"

SECTION_REF = re.compile(rf"(?<![\d.])({SECTION})(?![\d.])")
CHAPTER_REF = re.compile(r"(?<![\d.])(\d{1,2})장")
PRINCIPLE_REF = re.compile(r"원칙 (\d{1,2})")
ITEM_REF = re.compile(r"(?<![\d.])(\d{1,2})번")
OPEN_ITEM_REF = re.compile(r"미결(?: 목록)? (\d{1,2}(?:, \d{1,2})*)번")
CONCEPT_REF = re.compile(rf"개념(?: 문서)? ({REF}(?:, {REF})*)")
QUOTE_AFTER_REF = re.compile(rf'개념(?: 문서)? {REF}(?:, {REF})*(?:의 |에 |\()"([^"\n]+)"')
CODE_SPAN = re.compile(r"`[^`]*`")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def parse_concept(text: str) -> tuple[set[str], set[str], int]:
    """(장 번호 집합, 절 번호 집합, 마지막 장의 원칙 개수)를 돌려준다."""
    chapters: set[str] = set()
    sections: set[str] = set()
    principles = 0
    current = None
    for line in text.splitlines():
        m = re.match(r"^## (\d{1,2})\. ", line)
        if m:
            current = m.group(1)
            chapters.add(current)
            principles = 0
            continue
        m = re.match(rf"^### ({SECTION}) ", line)
        if m:
            sections.add(m.group(1))
            continue
        if current is not None and re.match(r"^\d{1,2}\. ", line):
            principles += 1
    return chapters, sections, principles


def check_ref(ref: str, chapters: set[str], sections: set[str], principles: int) -> str | None:
    """참조 하나가 틀렸으면 이유를, 맞으면 None을 돌려준다."""
    if re.fullmatch(SECTION, ref):
        return None if ref in sections else f"개념 문서에 {ref}절이 없다"
    chapter = re.match(r"\d{1,2}", ref).group(0)
    if chapter not in chapters:
        return f"개념 문서에 {chapter}장이 없다"
    m = PRINCIPLE_REF.search(ref)
    if m and not 1 <= int(m.group(1)) <= principles:
        return f"개념 문서에 원칙 {m.group(1)}이 없다(원칙은 {principles}개)"
    return None


def main(argv: list[str]) -> int:
    # 콘솔 인코딩에 없는 글자가 섞여도 출력하다 멈추지 않게 한다(Windows).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    here = Path(__file__).resolve().parent
    concept_path = Path(argv[1]) if len(argv) > 1 else here / "pytest-waves-concept.md"
    open_path = Path(argv[2]) if len(argv) > 2 else here / "pytest-waves-architecture-open-items.md"
    if len(argv) > 3:
        other_paths = [Path(arg) for arg in argv[3:]]
    else:
        main_docs = {concept_path.resolve(), open_path.resolve()}
        other_paths = sorted(
            path for path in concept_path.resolve().parent.glob("pytest-waves-*.md") if path not in main_docs
        )
    concept = concept_path.read_text(encoding="utf-8")
    open_items = open_path.read_text(encoding="utf-8")

    chapters, sections, principles = parse_concept(concept)
    items = set(re.findall(r"^## (\d{1,2})\. ", open_items, flags=re.M))
    concept_flat = normalize(concept)
    problems: list[str] = []
    refs = quotes = 0

    # 1. 개념 문서 안의 절과 장 참조
    for no, line in enumerate(concept.splitlines(), 1):
        if line.startswith("#"):
            continue
        bare = CODE_SPAN.sub("", line)
        for m in SECTION_REF.finditer(bare):
            refs += 1
            if m.group(1) not in sections:
                problems.append(f"{concept_path.name}:{no}: {m.group(1)}절이 없다")
        for m in CHAPTER_REF.finditer(bare):
            refs += 1
            if m.group(1) not in chapters:
                problems.append(f"{concept_path.name}:{no}: {m.group(1)}장이 없다")

    def check_concept_refs(name: str, no: int, line: str, bare: str) -> None:
        """한 줄에서 개념 문서를 가리키는 참조와 인용을 본다."""
        nonlocal refs, quotes
        for m in CONCEPT_REF.finditer(bare):
            for ref in m.group(1).split(", "):
                refs += 1
                why = check_ref(ref, chapters, sections, principles)
                if why:
                    problems.append(f"{name}:{no}: {why}")
        for m in QUOTE_AFTER_REF.finditer(line):
            quotes += 1
            if normalize(m.group(1)) not in concept_flat:
                problems.append(f'{name}:{no}: 인용이 개념 문서에 없다: "{m.group(1)}"')

    # 2, 3. 미결 목록의 개념 참조, 항목 참조, 인용
    for no, line in enumerate(open_items.splitlines(), 1):
        bare = CODE_SPAN.sub("", line)
        check_concept_refs(open_path.name, no, line, bare)
        for m in ITEM_REF.finditer(bare):
            refs += 1
            if m.group(1) not in items:
                problems.append(f"{open_path.name}:{no}: 미결 목록에 {m.group(1)}번이 없다")

    # 4. 그 밖의 문서의 개념 참조, 미결 목록 참조, 인용
    for path in other_paths:
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            bare = CODE_SPAN.sub("", line)
            check_concept_refs(path.name, no, line, bare)
            for m in OPEN_ITEM_REF.finditer(bare):
                for item in m.group(1).split(", "):
                    refs += 1
                    if item not in items:
                        problems.append(f"{path.name}:{no}: 미결 목록에 {item}번이 없다")

    print("본 문서:", ", ".join(path.name for path in [concept_path, open_path, *other_paths]))
    for problem in problems:
        print("문제:", problem)
    print(f"참조 {refs}개, 인용 {quotes}개를 봤다.", f"문제 {len(problems)}건" if problems else "문제 없음")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
