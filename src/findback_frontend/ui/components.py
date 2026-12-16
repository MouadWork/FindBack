"""Reusable pieces of the interface. All user text is escaped before it is shown.

Icons come from :mod:`findback_frontend.ui.icons` (constant markup) or are emoji
chosen here; neither ever carries user input.
"""

from collections.abc import Sequence
from html import escape
from typing import Literal

import streamlit as st

from findback_contracts.enums import ItemStatus, ItemType
from findback_contracts.items import ItemPublic
from findback_frontend.presentation import (
    CATEGORY_LABELS,
    STATUS_LABELS,
    TYPE_LABELS,
    nice_date,
    safe_thumbnail,
    short,
)
from findback_frontend.session import config
from findback_frontend.ui import icons

DEV_SIGN_IN_NOTE = (
    "This local demo uses the development sign-in of the Firebase emulator: "
    "pick any name, no password."
)
GOOGLE_SIGN_IN_NOTE = "Sign in with your Google account."
DEMO_MARKER = "[Demo]"


def hero(title: str, subtitle: str, eyebrow: str = "", steps: Sequence[str] = ()) -> None:
    """The large navy welcome banner. ``steps`` become numbered chips under the text."""
    howto = "".join(
        f"<div><b>{number}</b>{escape(step)}</div>" for number, step in enumerate(steps, 1)
    )
    st.html(
        f'<div class="fb-hero"><div class="fb-eyebrow">{icons.SEARCH} {escape(eyebrow)}</div>'
        f"<h1>{escape(title)}</h1><p>{escape(subtitle)}</p>"
        + (f'<div class="fb-howto">{howto}</div>' if howto else "")
        + "</div>"
    )


def page_header(title: str, subtitle: str, icon: str) -> None:
    """Title row of an inner page. ``icon`` is trusted markup from ``icons``."""
    st.html(
        f'<div class="fb-head"><div class="chip">{icon}</div>'
        f"<div><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div></div>"
    )


def stat(label: str, value: int | str, icon: str = "", tone: str = "navy", hint: str = "") -> None:
    st.html(
        f'<div class="fb-stat tone-{escape(tone, quote=True)}"><div class="ico">{icon}</div><div>'
        f'<div class="label">{escape(label)}</div>'
        f'<div class="value">{escape(str(value))}</div>'
        f'<div class="hint">{escape(hint)}</div></div></div>'
    )


def section(title: str, subtitle: str = "") -> None:
    st.html(
        f'<div class="fb-section"><div><h3>{escape(title)}</h3>'
        + (f"<p>{escape(subtitle)}</p>" if subtitle else "")
        + "</div></div>"
    )


def sub_heading(number: str, title: str, subtitle: str = "") -> None:
    """A numbered heading inside a panel (used by the report steps)."""
    st.html(
        f'<div class="fb-sub"><div class="num">{escape(number)}</div><div>'
        f"<h4>{escape(title)}</h4>"
        + (f"<p>{escape(subtitle)}</p>" if subtitle else "")
        + "</div></div>"
    )


def note(text: str, icon: str = icons.HELP) -> None:
    st.html(f'<div class="fb-note">{icon}<div>{escape(text)}</div></div>')


def sign_in_note() -> str:
    """How signing in works here: the dev login is mentioned only outside production."""
    return DEV_SIGN_IN_NOTE if config().dev_tools else GOOGLE_SIGN_IN_NOTE


def sign_in_button(width: Literal["content", "stretch"] = "content") -> None:
    """The one sign-in link: Google in production, the local demo login otherwise."""
    settings = config()
    st.link_button(
        settings.sign_in_label,
        settings.sign_in_url,
        type="primary",
        icon=":material/login:",
        width=width,
    )


def empty_state(title: str, text: str, icon: str = icons.BOX) -> None:
    st.html(
        f'<div class="fb-empty"><div class="big">{icon}</div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
    )


def tile(icon: str, title: str, text: str) -> str:
    """Markup for one feature tile; callers place it with ``st.html``."""
    return (
        f'<div class="fb-tile"><div class="ico">{icon}</div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
    )


def status_card(title: str, text: str, pill: str, icon: str = icons.CPU) -> None:
    st.html(
        f'<div class="fb-status"><div class="ico">{icon}</div><div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p>"
        f'<span class="fb-pill">{escape(pill)}</span></div></div>'
    )


def fact(label: str, icon: str) -> None:
    """The small label above one detail value (the value itself is ``st.text``)."""
    st.html(f'<div class="fb-fact">{icon}{escape(label)}</div>')


def is_demo(item: ItemPublic) -> bool:
    return item.title.startswith(DEMO_MARKER) or item.owner_name.startswith(DEMO_MARKER)


def badges(item: ItemPublic) -> str:
    kind = "fb-lost" if item.type is ItemType.LOST else "fb-found"
    state = "fb-open" if item.status is ItemStatus.ACTIVE else "fb-returned"
    html = (
        f'<span class="fb-badge {kind}">{TYPE_LABELS[item.type]}</span>'
        f'<span class="fb-badge {state}">{STATUS_LABELS[item.status]}</span>'
    )
    if is_demo(item):
        html += '<span class="fb-badge fb-demo">Demo data</span>'
    return html


def picture(item: ItemPublic) -> str:
    thumbnail = safe_thumbnail(item.thumbnail_data_url)
    if thumbnail is None:
        icon = CATEGORY_LABELS[item.category].split(" ", 1)[0]
        return f'<div class="fb-noimg"><span>{icon}</span>No photo</div>'
    return f'<img src="{escape(thumbnail, quote=True)}" alt="Item photo">'


def _category_name(item: ItemPublic) -> str:
    return CATEGORY_LABELS[item.category].split(" ", 1)[-1]


def item_card(item: ItemPublic) -> None:
    st.html(
        f'<div class="fb-card"><div class="fb-media">{picture(item)}'
        f'<div class="over">{badges(item)}</div></div>'
        f'<div class="fb-body"><div class="fb-cat">{escape(_category_name(item))}</div>'
        f"<h4>{escape(item.title)}</h4>"
        f'<div class="fb-desc">{escape(short(item.description))}</div>'
        f'<div class="fb-meta">{icons.PIN}{escape(item.campus_area)}</div>'
        f'<div class="fb-meta">{icons.CALENDAR}{escape(nice_date(item.date))}'
        f" &nbsp;·&nbsp; {icons.PALETTE}{escape(item.color)}</div>"
        f"</div></div>"
    )


def item_grid(items: list[ItemPublic], key: str, columns: int = 3) -> str | None:
    """Cards in a grid. Returns the id of the item whose details were asked for."""
    chosen: str | None = None
    for start in range(0, len(items), columns):
        row = st.columns(columns, gap="medium")
        for column, item in zip(row, items[start : start + columns], strict=False):
            with column, st.container(key=f"fbcard-{key}-{item.id}"):
                item_card(item)
                if st.button("View details", key=f"{key}-{item.id}", width="stretch"):
                    chosen = item.id
    return chosen
