#!/usr/bin/env python3
"""Check the references and quotations in the pytest-waves documents.

Usage
    python check_docs.py [CONCEPT] [OPEN_ITEMS] [OTHER ...]

Without arguments, the script reads pytest-waves-concept.md and
pytest-waves-architecture-open-items.md from its own directory.  Without
OTHER, it also reads every other pytest-waves-*.md in the directory of the
concept document.  It exits with status 1 if it finds a problem.

What it checks
    1. Section references inside the concept document point to existing
       sections.  Outside headings and code spans, every "X.Y", with or
       without "§" (for example "(§5.2)" or "§7.1"), and every "§N" (for
       example "(§5)") is checked.
    2. In the open items list, the references "concept §X.Y", "concept §N",
       "concept §N, principle M" and "item N" point to an existing section,
       principle or item.  A principle number is checked against the
       numbered principles in the last section of the concept document.
    3. Quotations that the open items list takes from the concept document
       appear word for word in the concept document.  A quotation is
       recognized only when it is followed by a space and "(concept §", as in
       "..." (concept §4.1); quotations in other forms are not checked.
    4. In the other documents, the concept references of point 2, the
       references "open item N" and the quotations of point 3 are correct.
       A bare "item N" is checked only in the open items list.

References can share one prefix only when they are separated by ", " or
" and " (no serial comma) and each concept reference repeats "§", as in
"concept §4.1, §4.2 and §4.3" or "open items 5 and 11".  After any other
separator, the remaining references are not checked.  Whether the documents
agree in content cannot be checked by this script; people check that by
reading them.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SECTION = r"\d{1,2}\.\d{1,2}"
CHAPTER = r"\d{1,2}(?!\.?\d)(?:, principle \d{1,2})?"
REF = rf"§(?:{SECTION}|{CHAPTER})"
AND = r"(?:, | and )"
NUMBERS = rf"\d{{1,2}}(?!\d)(?:{AND}\d{{1,2}}(?!\d))*"

SECTION_REF = re.compile(rf"(?<![\d.])({SECTION})(?!\.?\d)")
CHAPTER_REF = re.compile(r"§(\d{1,2})(?!\.?\d)")
PRINCIPLE_REF = re.compile(r"principle (\d{1,2})")
ITEM_REF = re.compile(rf"(?<![\w-])[Ii]tems? ({NUMBERS})")
OPEN_ITEM_REF = re.compile(rf"(?<![\w-])[Oo]pen items? ({NUMBERS})")
CONCEPT_REF = re.compile(rf"(?<![\w-])[Cc]oncept (?:document )?({REF}(?:{AND}{REF})*)")
QUOTE_BEFORE_REF = re.compile(rf'"([^"\n]+)" \([Cc]oncept (?:document )?{REF}')
CODE_SPAN = re.compile(r"`[^`]*`")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def parse_concept(text: str) -> tuple[set[str], set[str], int]:
    """Return (section numbers, subsection numbers, number of principles in the last section)."""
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
    """Return why a reference is wrong, or None if it is correct."""
    ref = ref.lstrip("§")
    if re.fullmatch(SECTION, ref):
        return None if ref in sections else f"the concept document has no section {ref}"
    chapter = re.match(r"\d{1,2}", ref).group(0)
    if chapter not in chapters:
        return f"the concept document has no section {chapter}"
    m = PRINCIPLE_REF.search(ref)
    if m and not 1 <= int(m.group(1)) <= principles:
        return f"the concept document has no principle {m.group(1)} (it has {principles})"
    return None


def main(argv: list[str]) -> int:
    # Keep printing even if the output has characters that the console encoding lacks (Windows).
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

    # 1. Section references inside the concept document
    for no, line in enumerate(concept.splitlines(), 1):
        if line.startswith("#"):
            continue
        bare = CODE_SPAN.sub("", line)
        for m in SECTION_REF.finditer(bare):
            refs += 1
            if m.group(1) not in sections:
                problems.append(f"{concept_path.name}:{no}: there is no section {m.group(1)}")
        for m in CHAPTER_REF.finditer(bare):
            refs += 1
            if m.group(1) not in chapters:
                problems.append(f"{concept_path.name}:{no}: there is no section {m.group(1)}")

    def check_concept_refs(name: str, no: int, line: str, bare: str) -> None:
        """Check the references to the concept document and the quotations from it in one line."""
        nonlocal refs, quotes
        for m in CONCEPT_REF.finditer(bare):
            for ref in re.findall(REF, m.group(1)):
                refs += 1
                why = check_ref(ref, chapters, sections, principles)
                if why:
                    problems.append(f"{name}:{no}: {why}")
        for m in QUOTE_BEFORE_REF.finditer(line):
            quotes += 1
            if normalize(m.group(1)) not in concept_flat:
                problems.append(f'{name}:{no}: quotation not found in the concept document: "{m.group(1)}"')

    # 2, 3. References to the concept document and to items, and quotations, in the open items list
    for no, line in enumerate(open_items.splitlines(), 1):
        bare = CODE_SPAN.sub("", line)
        check_concept_refs(open_path.name, no, line, bare)
        for m in ITEM_REF.finditer(bare):
            for item in re.findall(r"\d{1,2}", m.group(1)):
                refs += 1
                if item not in items:
                    problems.append(f"{open_path.name}:{no}: the open items list has no item {item}")

    # 4. References to the concept document and to the open items list, and quotations, in the other documents
    for path in other_paths:
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            bare = CODE_SPAN.sub("", line)
            check_concept_refs(path.name, no, line, bare)
            for m in OPEN_ITEM_REF.finditer(bare):
                for item in re.findall(r"\d{1,2}", m.group(1)):
                    refs += 1
                    if item not in items:
                        problems.append(f"{path.name}:{no}: the open items list has no item {item}")

    print("documents:", ", ".join(path.name for path in [concept_path, open_path, *other_paths]))
    for problem in problems:
        print("problem:", problem)
    print(
        f"checked {refs} references and {quotes} quotations:",
        f"{len(problems)} problems" if problems else "no problems",
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
