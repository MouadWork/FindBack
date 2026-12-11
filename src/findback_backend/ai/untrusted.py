"""Untrusted text handling, ported from the original ``src/lib/aiTasks.ts``.

``wrap_untrusted_text``: every Unicode control character (category ``Cc``, decision
P2-3) is replaced by a space, as the original replaced code points below 32. Other
invisible characters (category ``Cf``) are kept. The text is then trimmed, cut to
``max_len`` and wrapped in ``<untrusted_{label}>`` tags.
"""

import re
import unicodedata
from typing import Final

DEFAULT_MAX_LEN: Final = 1000
_LABEL = re.compile(r"[a-z][a-z_]*")
_FENCED_JSON = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def _without_control_characters(text: str) -> str:
    return "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in text)


def wrap_untrusted_text(label: str, text: str, max_len: int = DEFAULT_MAX_LEN) -> str:
    if not _LABEL.fullmatch(label):
        raise ValueError("label must be lowercase letters and underscores")
    safe = _without_control_characters(text).strip()[:max_len]
    return f"<untrusted_{label}>\n{safe}\n</untrusted_{label}>"


def extract_json_string(raw: str) -> str:
    """The JSON part of a model reply: inside a code fence, else from first ``{`` to last ``}``."""
    trimmed = raw.strip()
    fenced = _FENCED_JSON.search(trimmed)
    if fenced and fenced.group(1):
        return fenced.group(1).strip()
    first_brace = trimmed.find("{")
    last_brace = trimmed.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return trimmed[first_brace : last_brace + 1]
    return trimmed
