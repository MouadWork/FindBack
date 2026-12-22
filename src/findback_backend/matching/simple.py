"""Simple attribute match: a deterministic comparison without any AI (section 8.5, B1).

It compares only what the public item page shows: category, the words of the title and
description, colour, campus area, date, and the object labels detected on an approved
thumbnail. It never reads secrets, claim answers, chats or photos, never calls a model,
and returns the same answer for the same posts.

Every result says exactly which details agree, so nothing is presented as more than it
is. It is shown with its own label and is never used silently in place of AI ranking.
A candidate is listed only when it shares the category or at least two words, and when
its score reaches ``MIN_SCORE``.
"""

import datetime
import re
from collections.abc import Sequence
from typing import Final

from findback_backend.domain.models import Item
from findback_contracts.enums import DetectionStatus, ItemType
from findback_contracts.matches import SimpleMatch

MIN_SCORE: Final = 4
MAX_RESULTS: Final = 10
MAX_SHARED_WORDS: Final = 5
DATE_WINDOW_DAYS: Final = 30  # found within this many days of the loss counts as fitting

# Points per agreeing detail. Words count once each, up to WORD_POINTS_MAX.
CATEGORY_POINTS: Final = 3
WORD_POINTS: Final = 2
WORD_POINTS_MAX: Final = 6
COLOR_POINTS: Final = 2
AREA_POINTS: Final = 1
DATE_POINTS: Final = 1
OBJECT_POINTS: Final = 2

MIN_WORD_LENGTH: Final = 3
STOP_WORDS: Final = frozenset(
    {
        "and", "are", "but", "for", "from", "had", "has", "have", "her", "his", "its",
        "not", "one", "our", "she", "that", "the", "their", "them", "then", "there",
        "this", "was", "were", "with", "you", "your", "near", "into", "onto", "very",
        "lost", "found", "item", "left", "some", "inside", "small", "big", "large",
        "today", "yesterday", "morning", "afternoon", "evening", "around", "about",
        "please", "maybe", "probably", "think", "also", "just",
    }
)  # fmt: skip
_WORD = re.compile(r"[^\W_]+")


def words(text: str) -> frozenset[str]:
    """Lower-case words of three letters or more, without common filler words.

    A plural ``s`` is dropped (``keys`` and ``key`` agree); ``ss`` endings are kept.
    """
    found: set[str] = set()
    for word in _WORD.findall(text.casefold()):
        if word.endswith("s") and not word.endswith("ss") and len(word) > MIN_WORD_LENGTH:
            word = word[:-1]
        if len(word) >= MIN_WORD_LENGTH and word not in STOP_WORDS and not word.isdigit():
            found.add(word)
    return frozenset(found)


def _same_text(first: str, second: str) -> bool | None:
    """Whether two short fields say the same, ``None`` when either is blank."""
    left, right = words(first), words(second)
    if not left or not right:
        return None
    return bool(left & right)


def _date(value: str) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def days_after_loss(source: Item, candidate: Item) -> int | None:
    """The found post's date minus the lost post's date; ``None`` if either is unreadable."""
    lost, found = (source, candidate) if source.type is ItemType.LOST else (candidate, source)
    lost_day, found_day = _date(lost.date), _date(found.date)
    if lost_day is None or found_day is None:
        return None
    return (found_day - lost_day).days


def _labels(item: Item) -> frozenset[str]:
    if item.detection is None or item.detection.status is not DetectionStatus.OK:
        return frozenset()
    return frozenset(found.label for found in item.detection.objects)


def compare(source: Item, candidate: Item) -> SimpleMatch:
    """How one candidate compares with the source. Pure: no I/O, no clock, no AI."""
    shared = sorted(
        words(f"{source.title} {source.description}")
        & words(f"{candidate.title} {candidate.description}")
    )
    same_category = source.category is candidate.category
    same_color = _same_text(source.color, candidate.color)
    same_area = _same_text(source.campus_area, candidate.campus_area)
    days = days_after_loss(source, candidate)
    dates_fit = None if days is None else 0 <= days <= DATE_WINDOW_DAYS
    objects = sorted(_labels(source) & _labels(candidate))
    score = (
        (CATEGORY_POINTS if same_category else 0)
        + min(len(shared) * WORD_POINTS, WORD_POINTS_MAX)
        + (COLOR_POINTS if same_color else 0)
        + (AREA_POINTS if same_area else 0)
        + (DATE_POINTS if dates_fit else 0)
        + (OBJECT_POINTS if objects else 0)
    )
    return SimpleMatch(
        item_id=candidate.id,
        title=candidate.title,
        score=score,
        same_category=same_category,
        shared_words=shared[:MAX_SHARED_WORDS],
        same_color=same_color,
        same_campus_area=same_area,
        days_after_loss=days,
        dates_fit=dates_fit,
        shared_objects=objects,
    )


MIN_SHARED_WORDS: Final = 2  # lists a candidate from another category
NO_DATE_GAP: Final = 10**6


def related(match: SimpleMatch) -> bool:
    """The two posts share the category or at least ``MIN_SHARED_WORDS`` words."""
    return match.same_category or len(match.shared_words) >= MIN_SHARED_WORDS


def is_listed(match: SimpleMatch) -> bool:
    return related(match) and match.score >= MIN_SCORE


def _order(match: SimpleMatch) -> tuple[int, int, str]:
    gap = NO_DATE_GAP if match.days_after_loss is None else abs(match.days_after_loss)
    return (-match.score, gap, match.item_id)


def simple_matches(source: Item, candidates: Sequence[Item]) -> list[SimpleMatch]:
    """Candidates worth a look, highest score first, at most ``MAX_RESULTS``.

    Ties are broken by the smaller date gap, then by item ID, so the order never depends
    on how Firestore returned the candidates.
    """
    listed = [match for match in (compare(source, item) for item in candidates) if is_listed(match)]
    return sorted(listed, key=_order)[:MAX_RESULTS]
