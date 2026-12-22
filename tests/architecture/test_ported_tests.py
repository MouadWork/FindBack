"""All 13 unit tests of the original FindBack are ported (architecture section 11, Phase 2).

Each port is a function named ``test_original_*`` whose docstring names the original
file and test title. This test finds them by reading the test sources.
"""

import ast
import re
from pathlib import Path

UNIT_TESTS = Path(__file__).resolve().parents[1] / "backend" / "unit"

# Original file -> exact original test titles ("describe > it").
ORIGINAL_TESTS: dict[str, frozenset[str]] = {
    "src/lib/searchFilter.test.ts": frozenset(
        {
            "filterItems > filters active items by default and matches type/category/color/area",
            "filterItems > filters by extracted keywords and date range",
            "filterItems > extracts color, category, and keywords in parseBasicSearchIntent "
            "fallback",
        }
    ),
    "src/lib/ai.test.ts": frozenset(
        {
            "formatInferenceSourceLabel > formats ON_DEVICE accurately",
            "formatInferenceSourceLabel > formats IN_CLOUD accurately",
            "formatInferenceSourceLabel > handles undefined safely",
        }
    ),
    "src/lib/aiTasks.test.ts": frozenset(
        f"aiTasks JSON parsing & safety guards > {title}"
        for title in (
            "wraps untrusted text and strips control characters",
            "extracts JSON from markdown fences",
            "validates sensitive photo check and ID/bank-card blocking flag",
            "normalizes invalid category to other in item description",
            "filters unknown candidate IDs and sorts match tiers",
            "parses ownership questions and rejects empty lists",
            "parses search intent and scam warning JSON",
        )
    ),
}
_DOCSTRING = re.compile(r"Ported from (?P<file>\S+): (?P<title>.+)", re.DOTALL)


def _ported() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(UNIT_TESTS.glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_original_"):
                doc = " ".join((ast.get_docstring(node) or "").split())
                match = _DOCSTRING.fullmatch(doc.rstrip("."))
                assert match, f"{path.name}::{node.name} has no 'Ported from' docstring"
                found.setdefault(match["file"], set()).add(match["title"])
    return found


def test_all_13_original_tests_are_ported_exactly_once() -> None:
    ported = _ported()
    assert {f: frozenset(t) for f, t in ported.items()} == ORIGINAL_TESTS
    assert sum(len(titles) for titles in ORIGINAL_TESTS.values()) == 13


def test_ported_tests_are_not_duplicated() -> None:
    names = [
        node.name
        for path in UNIT_TESTS.glob("test_*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_original_")
    ]
    assert len(names) == len(set(names)) == 13
