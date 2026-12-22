"""Browse filtering: the original ``filterItems``, ported line by line.

Parity (architecture C4): the backend loads the 100 newest items and filters them
in Python with exactly these rules. Dates are compared as ``YYYY-MM-DD`` strings,
as in the original.
"""

from collections.abc import Iterable
from typing import Protocol

from findback_contracts.search import ItemSearchFilters


class SearchableItem(Protocol):
    """The item fields the filter reads (domain items and public item views both fit)."""

    @property
    def type(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def category(self) -> str: ...
    @property
    def color(self) -> str: ...
    @property
    def description(self) -> str: ...
    @property
    def campus_area(self) -> str: ...
    @property
    def date(self) -> str: ...
    @property
    def status(self) -> str: ...


def filter_items[T: SearchableItem](items: Iterable[T], filters: ItemSearchFilters) -> list[T]:
    color_filter = filters.color.strip().lower()
    area_filter = filters.campus_area.strip().lower()
    text_tokens = [t for t in filters.query_text.strip().lower().split() if len(t) > 1]
    search_tokens = list(filters.keywords) if filters.keywords else text_tokens

    def keep(item: T) -> bool:
        if filters.type != "all" and item.type != filters.type:
            return False
        if filters.category != "all" and item.category != filters.category:
            return False
        if filters.status != "all" and item.status != filters.status:
            return False
        if color_filter and color_filter not in item.color.lower():
            return False
        if area_filter and area_filter not in item.campus_area.lower():
            return False
        if filters.date_from and item.date < filters.date_from:
            return False
        if filters.date_to and item.date > filters.date_to:
            return False
        if search_tokens:
            haystack = " ".join(
                [item.title, item.description, item.color, item.campus_area, item.category]
            ).lower()
            if not any(token.lower() in haystack for token in search_tokens):
                return False
        return True

    return [item for item in items if keep(item)]
