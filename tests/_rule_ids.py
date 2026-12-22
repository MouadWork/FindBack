"""Every policy and service rule ID, read from the source (for the S5 leak checks)."""

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "src" / "findback_backend"
RULE_ID = re.compile(r'"([a-z_]+(?:\.[a-z_]+)+)"')


def policy_rule_ids() -> frozenset[str]:
    ids: set[str] = set()
    for folder in ("policies", "services"):
        for path in (BACKEND / folder).glob("*.py"):
            ids.update(RULE_ID.findall(path.read_text(encoding="utf-8")))
    return frozenset(ids)
