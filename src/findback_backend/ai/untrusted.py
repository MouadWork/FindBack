"""Untrusted text handling, ported from the original ``src/lib/aiTasks.ts``.

``wrap_untrusted_text``: every Unicode control character (category ``Cc``, decision
P2-3) is replaced by a space, as the original replaced code points below 32. Other
invisible characters (category ``Cf``) are kept. The text is then trimmed, cut to
``max_len`` and wrapped in ``<untrusted_{label}>`` tags.

Prompts use ``untrusted_json``, which is stricter: user data is sent as JSON, so its
structure survives any content, and every character that could imitate a tag or hide
text is written as a ``\\uXXXX`` escape. The data can therefore never close its own tag.
"""

import json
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


def _needs_escape(ch: str) -> bool:
    # Tags; then control, invisible, surrogate and line/paragraph separator characters.
    return ch in "<>&" or unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Zl", "Zp"}


def _escaped(ch: str) -> str:
    encoded = json.dumps(ch)[1:-1]
    return encoded if encoded.startswith("\\") else f"\\u{ord(ch):04x}"


def bounded(text: str, max_len: int) -> str:
    """The longest start of ``text`` that takes at most ``max_len`` characters in a prompt.

    Escapes count in full, so text made of escaped characters cannot grow a prompt.
    """
    size = 0
    for index, ch in enumerate(text):
        size += len(_escaped(ch) if _needs_escape(ch) or ch in '"\\' else ch)
        if size > max_len:
            return text[:index]
    return text


def untrusted_json(label: str, data: object) -> str:
    """``data`` as JSON inside ``<untrusted_{label}>`` tags that it cannot close.

    Cut long texts with ``bounded`` first: the JSON itself is never truncated.
    """
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    safe = "".join(_escaped(ch) if _needs_escape(ch) else ch for ch in encoded)
    return wrap_untrusted_text(label, safe, max_len=len(safe))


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
