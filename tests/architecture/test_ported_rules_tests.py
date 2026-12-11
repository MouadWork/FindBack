"""The 6 original security rules tests are ported to policy scenarios (Phase 3).

Each port is a function named ``test_rules_original_*`` whose docstring names the
original file and test title.
"""

import ast
import re
from pathlib import Path

SCENARIOS = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "unit"
    / "policies"
    / "test_rules_scenarios.py"
)
ORIGINAL_FILE = "tests/firestore.rules.test.ts"
ORIGINAL_TITLES = frozenset(
    f"FindBack Firestore Security Rules > {title}"
    for title in (
        "blocks unauthenticated item creation and allows owner CRUD",
        "protects itemSecrets strictly for the item owner",
        "enforces claims rules: found items only, no self-claim, no forged finderUid, "
        "finder-only decision",
        "restricts chat messages to participants and stops writes when blocked or closed",
        "prevents reverting returned items to active and blocks messages on closed chats",
        "allows create-only reports for signed-in users and denies reads/updates",
    )
)
_DOCSTRING = re.compile(r"Ported from (?P<file>\S+): (?P<title>.+)", re.DOTALL)


def test_all_6_original_rules_tests_are_ported_exactly_once() -> None:
    titles: list[str] = []
    for node in ast.walk(ast.parse(SCENARIOS.read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_rules_original_"):
            doc = " ".join((ast.get_docstring(node) or "").split())
            match = _DOCSTRING.fullmatch(doc.rstrip("."))
            assert match, f"{node.name} has no 'Ported from' docstring"
            assert match["file"] == ORIGINAL_FILE
            titles.append(match["title"])
    assert len(titles) == len(set(titles)) == 6
    assert frozenset(titles) == ORIGINAL_TITLES
