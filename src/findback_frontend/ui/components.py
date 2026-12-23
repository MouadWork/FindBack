"""Reusable pieces of the interface. All user text is escaped before it is shown.

Icons come from :mod:`findback_frontend.ui.icons` (constant markup) or are emoji
chosen here; neither ever carries user input.
"""

import json
from collections.abc import Sequence
from html import escape
from typing import Final, Literal

import streamlit as st

from findback_contracts.enums import ItemStatus, ItemType
from findback_contracts.items import ChosenObjectView, ItemPublic
from findback_frontend.config import REGISTER_LABEL, SIGN_IN_LABEL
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

SIGN_IN_NOTE = "Free. You only need an email address; it is never shown to other people."
DEMO_MARKER = "[Demo]"
Tone = Literal["neutral", "info", "good", "bad", "warn"]
_PILL_CLASS: Final[dict[str, str]] = {
    "neutral": "tone-neutral",
    "info": "tone-info",
    "good": "tone-good",
    "bad": "tone-bad",
    "warn": "",
}
FOOTER = (
    '<div class="fb-footer"><div><b>FindBack</b> · lost &amp; found, everywhere</div>'
    "<div>Original photos are never stored · private details are never shown publicly</div>"
    "</div>"
)


def hero(
    title: str,
    subtitle: str,
    eyebrow: str = "",
    *,
    actions: Sequence[str] = (),
    art: str = "",
    points: Sequence[str] = (),
) -> None:
    """The large navy banner. ``actions`` and ``art`` are trusted markup; the rest is text."""
    links = f'<div class="fb-hero-actions">{"".join(actions)}</div>' if actions else ""
    ticks = "".join(f"<span>{icons.CHECK}{escape(point)}</span>" for point in points)
    st.html(
        f'<div class="fb-hero{" with-art" if art else ""}"><div class="fb-hero-text">'
        f'<div class="fb-eyebrow">{icons.SEARCH} {escape(eyebrow)}</div>'
        f"<h1>{escape(title)}</h1><p>{escape(subtitle)}</p>{links}"
        + (f'<div class="fb-hero-points">{ticks}</div>' if ticks else "")
        + f"</div>{art}</div>"
    )


def match_art() -> str:
    """The landing page's illustration: two example reports that may be the same item."""
    return (
        '<div class="fb-art" aria-hidden="true">'
        f'<div class="note lost"><span class="fb-badge fb-lost">Lost</span>'
        f"<b>Grey backpack</b><small>{icons.PIN}Central station</small></div>"
        f'<div class="link">{icons.CHECK}<span>Possible match</span></div>'
        f'<div class="note found"><span class="fb-badge fb-found">Found</span>'
        f"<b>Backpack, grey, laptop sleeve</b><small>{icons.PIN}Station café</small></div>"
        '<div class="eg">Example</div></div>'
    )


def flow(steps: Sequence[tuple[str, str, str]]) -> None:
    """Numbered steps in a row: (icon markup, title, text)."""
    stages = "".join(
        f'<div class="stage"><div class="top"><span class="ico">{icon}</span>'
        f'<span class="n">Step {number}</span></div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
        for number, (icon, title, text) in enumerate(steps, 1)
    )
    st.html(f'<div class="fb-flow">{stages}</div>')


def action_card(
    name: str, tone: str, icon: str, title: str, text: str, button: str, *, primary: bool = False
) -> bool:
    """One large choice with its button. True when it is pressed."""
    with st.container(key=f"fbaction-{name}"):
        st.html(
            f'<div class="fb-action tone-{escape(tone, quote=True)}"><div class="ico">{icon}</div>'
            f"<div><h4>{escape(title)}</h4><p>{escape(text)}</p></div></div>"
        )
        return st.button(
            button,
            key=f"quick-{name}",
            type="primary" if primary else "secondary",
            width="stretch",
        )


def feature_rows(rows: Sequence[tuple[str, str, str, str, Tone]]) -> None:
    """What each feature does and whether it works now: (icon, title, text, state, tone)."""
    html = "".join(
        f'<div class="row"><div class="ico">{icon}</div><div class="txt"><h4>{escape(title)}</h4>'
        f"<p>{escape(text)}</p></div>{pill(state, tone)}</div>"
        for icon, title, text, state, tone in rows
    )
    st.html(f'<div class="fb-features">{html}</div>')


def crumbs(trail: Sequence[str]) -> str:
    """A breadcrumb trail; the last entry is the current page."""
    if not trail:
        return ""
    parts = [f"<span>{escape(step)}</span>" for step in trail[:-1]]
    parts.append(f'<span class="here">{escape(trail[-1])}</span>')
    return '<div class="fb-crumbs">' + '<span class="sep">/</span>'.join(parts) + "</div>"


def page_header(title: str, subtitle: str, icon: str, trail: Sequence[str] = ()) -> None:
    """Title row of an inner page, under an optional breadcrumb. ``icon`` is trusted markup."""
    st.html(
        crumbs(trail) + f'<div class="fb-head"><div class="chip">{icon}</div>'
        f"<div><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div></div>"
    )


def pill(text: str, tone: Tone = "neutral") -> str:
    """A small rounded status label (markup)."""
    return f'<span class="fb-pill inline {_PILL_CLASS[tone]}">{escape(text)}</span>'


def timeline(steps: Sequence[str], reached: int, *, stopped: bool = False) -> str:
    """Progress through ``steps``: the first ``reached`` are done, the next is current.

    ``stopped`` marks the current step as a dead end (for example a declined claim).
    """
    html = []
    for index, step in enumerate(steps):
        if index < reached:
            state, mark = "done", "✓"
        elif index == reached:
            state, mark = ("stop", "✕") if stopped else ("now", "")
        else:
            state, mark = "", ""
        html.append(f'<div class="t {state}"><div class="dot">{mark}</div>{escape(step)}</div>')
    return '<div class="fb-timeline">' + "".join(html) + "</div>"


def footer() -> None:
    st.html(FOOTER)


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


def auth_link(
    label: str,
    url: str,
    *,
    icon: str,
    primary: bool = True,
    width: Literal["content", "stretch"] = "content",
) -> None:
    """A link that leaves Streamlit for a backend sign-in or sign-out page, in this tab.

    Architecture U4: ``st.link_button`` always opens a new tab. In a real browser (Chrome,
    2026-12-17) that left the original tab showing the old state: still a guest after
    signing in, still "Signed in as" after signing out. A plain anchor navigates the
    tab itself, so the backend's redirect brings the user back to a fresh app. ``url``
    is built from the validated configuration; it is escaped all the same.
    """
    st.html(auth_anchor(label, url, icon=icon, primary=primary, stretch=width == "stretch"))


def leave_for(label: str, url: str, *, icon: str) -> None:
    """Go to a backend page by itself, in this tab. The link stays for a browser without scripts.

    ``url`` is built from the validated configuration. It is written into the script as JSON
    with ``<`` escaped, so it can only ever be a string there. The guard keeps a second run of
    the page from sending a single-use ticket twice.
    """
    target = json.dumps(url).replace("<", "\\u003c")
    script = (
        "<script>if (!window.findbackLeaving) { window.findbackLeaving = true; "
        f"window.location.replace({target}); }}</script>"
    )
    anchor = auth_anchor(label, url, icon=icon, primary=False, stretch=True)
    st.html(anchor + script, unsafe_allow_javascript=True)


def auth_anchor(
    label: str, url: str, *, icon: str, primary: bool = True, stretch: bool = False
) -> str:
    """The markup of :func:`auth_link`, for use inside a larger piece."""
    classes = " ".join(
        ["fb-authlink", "primary" if primary else "secondary"] + (["stretch"] if stretch else [])
    )
    return (
        f'<a class="{classes}" href="{escape(url, quote=True)}">'
        f"{icon}<span>{escape(label)}</span></a>"
    )


def sign_in_button(width: Literal["content", "stretch"] = "content") -> None:
    """The link to the backend's sign-in page."""
    auth_link(SIGN_IN_LABEL, config().sign_in_url, icon=icons.LOGIN, width=width)


def register_button(width: Literal["content", "stretch"] = "content") -> None:
    """The link to the backend's registration page."""
    auth_link(REGISTER_LABEL, config().register_url, icon=icons.USER, primary=False, width=width)


def sign_in_prompt(title: str, why: str) -> None:
    """The welcome card shown where a page needs an account, with the sign-in link.

    Callers place it in a panel.
    """
    st.html(
        f'<div class="fb-signin"><div class="fb-signin-ico">{icons.LOCK}</div>'
        f"<h3>{escape(title)}</h3><p>{escape(why)}</p>"
        f'<p class="fb-signin-how">{escape(SIGN_IN_NOTE)}</p></div>'
    )
    sign_in_button(width="stretch")
    register_button(width="stretch")


def empty_state(
    title: str, text: str, icon: str = icons.BOX, action: str | None = None, key: str = ""
) -> bool:
    """A calm placeholder for an empty list. With ``action``, a button: True when pressed."""
    name = "".join(c if c.isalnum() else "-" for c in (key or title).lower())
    with st.container(key=f"fbempty-{name}", horizontal_alignment="center"):
        st.html(
            f'<div class="fb-empty"><div class="big">{icon}</div>'
            f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
        )
        if action is None:
            return False
        return st.button(action, type="primary", key=key or f"empty-{title}")


def tile(icon: str, title: str, text: str) -> str:
    """Markup for one feature tile; callers place it with ``st.html``."""
    return (
        f'<div class="fb-tile"><div class="ico">{icon}</div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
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


def chosen_outline(chosen: ChosenObjectView | None) -> str:
    """The outline of the object a post is about, over its photo (markup).

    Only the owner's choice: other objects on the photo are nobody's business. The name comes
    from the detector's fixed list; a hand-drawn box has none.
    """
    if chosen is None:
        return ""
    box = chosen.box
    name = "" if chosen.label is None else f"<span>{escape(chosen.label.capitalize())}</span>"
    return (
        f'<div class="fb-box" style="left:{100 * box.x:.3f}%;top:{100 * box.y:.3f}%;'
        f'width:{100 * box.width:.3f}%;height:{100 * box.height:.3f}%">{name}</div>'
    )


def photo_viewer(item: ItemPublic) -> str:
    """The item photo, with the object the post is about outlined (markup)."""
    thumbnail = safe_thumbnail(item.thumbnail_data_url)
    if thumbnail is None:
        return f'<div class="fb-photo">{picture(item)}</div>'
    outline = chosen_outline(item.chosen_object)
    caption = ""
    if outline:
        caption = (
            f'<div class="fb-photo-caption">{icons.SCAN}The outline shows the '
            f"{'lost' if item.type is ItemType.LOST else 'found'} item.</div>"
        )
    return (
        f'<div class="fb-photo"><div class="fb-viewer">'
        f'<img src="{escape(thumbnail, quote=True)}" alt="Item photo">{outline}</div>'
        f"{caption}</div>"
    )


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
    with st.container(key=f"fbgrid-{key}"):
        for start in range(0, len(items), columns):
            row = st.columns(columns, gap="medium")
            for column, item in zip(row, items[start : start + columns], strict=False):
                with column, st.container(key=f"fbcard-{key}-{item.id}"):
                    item_card(item)
                    if st.button("View details", key=f"{key}-{item.id}", width="stretch"):
                        chosen = item.id
    return chosen
