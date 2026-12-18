"""Measuring matching on a labelled set of lost and found posts (pure: no I/O, no AI).

A case file holds found posts and lost posts. Each lost post names the found post that is
the same object (``match``), or ``null`` when none is. Every lost post is a query against
all found posts, passed newest first as ``MatchService`` passes them. A method returns the
candidate IDs it lists, best first; whatever it does not list counts as "not a match".

Metrics, over the queries that have a match unless said otherwise:

* ``recallAt[k]``: share of queries whose match is among the first ``k`` listed.
* ``precisionAt[k]``: relevant results in the first ``k`` divided by ``k`` (one relevant
  post per query, so it is at most ``1/k``).
* ``mrr``: mean reciprocal rank of the match (0 when it is not listed).
* ``listedPrecision``: over all queries, listed results that are the match.
* ``listedRecall``: share of matches that are listed at all.
* ``falsePositiveRate``: over all queries, listed non-matches divided by all non-match
  candidates.
* ``falseAlarmRate``: share of queries *without* a match that list anything.
* ``latencyMs``: per query; ``failures``: queries the method could not answer.
"""

import json
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from findback_backend.domain.models import Item
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType

K_VALUES: Final = (1, 3, 5)
_FIELDS: Final = ("id", "title", "category", "color", "campusArea", "date", "description")


class CaseError(ValueError):
    """The case file is not usable."""


@dataclass(frozen=True)
class Query:
    item: Item
    match: str | None


@dataclass(frozen=True)
class CaseSet:
    name: str
    version: int
    found: tuple[Item, ...]  # newest first
    queries: tuple[Query, ...]


@dataclass(frozen=True)
class Outcome:
    """What one method listed for one query, and how long it took."""

    listed: tuple[str, ...]
    latency_ms: float
    failed: bool = False


def _item(raw: object, kind: ItemType, order: int) -> Item:
    if not isinstance(raw, Mapping):
        raise CaseError("every post must be a JSON object")
    missing = [name for name in _FIELDS if not isinstance(raw.get(name), str)]
    if missing:
        raise CaseError(f"post {raw.get('id')!r} lacks text fields {missing}")
    try:
        category = ItemCategory(raw["category"])
    except ValueError:
        raise CaseError(f"post {raw['id']!r} has an unknown category") from None
    return Item(
        id=raw["id"],
        owner_uid=f"evaluation-{kind.value}",
        owner_name="",
        type=kind,
        title=raw["title"],
        category=category,
        color=raw["color"],
        description=raw["description"],
        campus_area=raw["campusArea"],
        date=raw["date"],
        status=ItemStatus.ACTIVE,
        questions=(),
        created_at=order,
        updated_at=order,
    )


def parse_cases(text: str) -> CaseSet:
    try:
        raw = json.loads(text)
    except ValueError:
        raise CaseError("the case file is not JSON") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("found"), list):
        raise CaseError("the case file needs a list of found posts")
    if not isinstance(raw.get("lost"), list) or not raw["lost"]:
        raise CaseError("the case file needs at least one lost post")
    found = [_item(entry, ItemType.FOUND, n) for n, entry in enumerate(raw["found"])]
    ids = [item.id for item in found]
    if len(set(ids)) != len(ids):
        raise CaseError("found post IDs repeat")
    queries = []
    for n, entry in enumerate(raw["lost"]):
        item = _item(entry, ItemType.LOST, n)
        match = entry.get("match")
        if match is not None and match not in ids:
            raise CaseError(f"lost post {item.id!r} names an unknown match")
        queries.append(Query(item, match))
    version = raw.get("version", 0)
    if type(version) is not int:
        raise CaseError("version must be a whole number")
    newest = sorted(found, key=lambda item: (item.date, item.created_at), reverse=True)
    return CaseSet(str(raw.get("name", "")), version, tuple(newest), tuple(queries))


Method = Callable[[Item, Sequence[Item]], Outcome]


def run(cases: CaseSet, method: Method) -> list[Outcome]:
    return [method(query.item, cases.found) for query in cases.queries]


def _rate(part: float, whole: float) -> float | None:
    return None if whole == 0 else round(part / whole, 4)


def score(cases: CaseSet, outcomes: Sequence[Outcome]) -> dict[str, Any]:
    """The metrics of the module docstring. ``None`` means "no query to measure on"."""
    pairs = list(zip(cases.queries, outcomes, strict=True))
    with_match = [(q, o) for q, o in pairs if q.match is not None]
    without = [(q, o) for q, o in pairs if q.match is None]

    def rank(query: Query, outcome: Outcome) -> int | None:
        return outcome.listed.index(query.match) + 1 if query.match in outcome.listed else None

    ranks = [rank(q, o) for q, o in with_match]
    listed_total = sum(len(o.listed) for _, o in pairs)
    relevant_listed = sum(1 for r in ranks if r is not None)
    non_match_pairs = sum(len(cases.found) - (q.match is not None) for q, _ in pairs)
    latencies = [o.latency_ms for o in outcomes]
    return {
        "queries": len(pairs),
        "queriesWithMatch": len(with_match),
        "queriesWithoutMatch": len(without),
        "failures": sum(o.failed for o in outcomes),
        "recallAt": {
            str(k): _rate(sum(1 for r in ranks if r is not None and r <= k), len(ranks))
            for k in K_VALUES
        },
        "precisionAt": {
            str(k): _rate(sum(1 for r in ranks if r is not None and r <= k), len(ranks) * k)
            for k in K_VALUES
        },
        "mrr": _rate(sum(1 / r for r in ranks if r is not None), len(ranks)),
        "listedPrecision": _rate(relevant_listed, listed_total),
        "listedRecall": _rate(relevant_listed, len(ranks)),
        "falsePositiveRate": _rate(listed_total - relevant_listed, non_match_pairs),
        "falseAlarmRate": _rate(sum(1 for _, o in without if o.listed), len(without)),
        "meanListed": _rate(listed_total, len(pairs)),
        "latencyMs": {
            "mean": round(statistics.fmean(latencies), 1),
            "median": round(statistics.median(latencies), 1),
            "max": round(max(latencies), 1),
        },
    }


def per_query(cases: CaseSet, outcomes: Sequence[Outcome]) -> list[dict[str, Any]]:
    """What each query listed, for reading a report by hand."""
    return [
        {
            "query": q.item.id,
            "match": q.match,
            "listed": list(o.listed),
            "failed": o.failed,
            "latencyMs": round(o.latency_ms, 1),
        }
        for q, o in zip(cases.queries, outcomes, strict=True)
    ]
