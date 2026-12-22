"""Reusable pieces of the interface. All user text is escaped before it is shown.

Icons come from :mod:`findback_frontend.ui.icons` (constant markup) or are emoji
chosen here; neither ever carries user input.
"""

from collections.abc import Sequence
from html import escape
from typing import Final, Literal

import streamlit as st

from findback_contracts.detections import DetectionResult
from findback_contracts.enums import DetectionStatus, ItemStatus, ItemType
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
Tone = Literal["neutral", "info", "good", "bad", "warn"]
_PILL_CLASS: Final[dict[str, str]] = {
    "neutral": "tone-neutral",
    "info": "tone-info",
    "good": "tone-good",
    "bad": "tone-bad",
    "warn": "",
}
FOOTER = (
    '<div class="fb-footer"><div><b>FindBack</b> · campus lost &amp; found</div>'
    "<div>Original photos are never stored · private details are never shown publicly</div>"
    "</div>"
)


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


def sign_in_note() -> str:
    """How signing in works here: the dev login is mentioned only outside production."""
    return DEV_SIGN_IN_NOTE if config().dev_tools else GOOGLE_SIGN_IN_NOTE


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
    classes = " ".join(
        ["fb-authlink", "primary" if primary else "secondary"]
        + (["stretch"] if width == "stretch" else [])
    )
    st.html(
        f'<a class="{classes}" href="{escape(url, quote=True)}">'
        f"{icon}<span>{escape(label)}</span></a>"
    )


def sign_in_button(width: Literal["content", "stretch"] = "content") -> None:
    """The one sign-in link: Google in production, the local demo login otherwise."""
    settings = config()
    auth_link(settings.sign_in_label, settings.sign_in_url, icon=icons.LOGIN, width=width)


DEV_SIGN_IN_TAG = "Development sign-in · Firebase emulator"


def sign_in_prompt(title: str, why: str) -> None:
    """The welcome card shown where a page needs an account, with the sign-in link.

    Outside production a small tag says the link opens the emulator's development
    sign-in, so it is never mistaken for Google sign-in. Callers place it in a panel.
    """
    tag = (
        f'<div class="fb-signin-dev">{icons.CPU}{escape(DEV_SIGN_IN_TAG)}</div>'
        if config().dev_tools
        else ""
    )
    st.html(
        f'<div class="fb-signin"><div class="fb-signin-ico">{icons.LOCK}</div>'
        f"<h3>{escape(title)}</h3><p>{escape(why)}</p>"
        f'<p class="fb-signin-how">{escape(sign_in_note())}</p>{tag}</div>'
    )
    sign_in_button(width="stretch")


def empty_state(
    title: str, text: str, icon: str = icons.BOX, action: str | None = None, key: str = ""
) -> bool:
    """A calm placeholder for an empty list. With ``action``, a button: True when pressed."""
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


def detection_boxes(result: DetectionResult | None) -> str:
    """Labelled outlines of detected objects, placed over a photo (markup, numbers only)."""
    if result is None or result.status is not DetectionStatus.OK:
        return ""
    return "".join(
        f'<div class="fb-box" style="left:{100 * o.box.x:.3f}%;top:{100 * o.box.y:.3f}%;'
        f'width:{100 * o.box.width:.3f}%;height:{100 * o.box.height:.3f}%">'
        f"<span>{escape(o.label)} {round(o.confidence * 100)}%</span></div>"
        for o in result.objects
    )


def detection_chips(result: DetectionResult | None) -> str:
    """Detected labels as chips, most confident first (markup)."""
    if result is None or result.status is not DetectionStatus.OK or not result.objects:
        return ""
    found = sorted(result.objects, key=lambda o: -o.confidence)
    chips = "".join(
        f'<span class="fb-chip">{icons.SCAN}{escape(o.label)}'
        f"<small>{round(o.confidence * 100)}%</small></span>"
        for o in found
    )
    return f'<div class="fb-chips">{chips}</div>'


def photo_viewer(item: ItemPublic, *, show_detections: bool = True) -> str:
    """The item photo, with detected objects outlined when there are any (markup)."""
    thumbnail = safe_thumbnail(item.thumbnail_data_url)
    if thumbnail is None:
        return f'<div class="fb-photo">{picture(item)}</div>'
    boxes = detection_boxes(item.detection) if show_detections else ""
    caption = ""
    if boxes:
        caption = (
            f'<div class="fb-photo-caption">{icons.SCAN}Outlines show objects found by '
            "local detection: hints only.</div>"
        )
    return (
        f'<div class="fb-photo"><div class="fb-viewer">'
        f'<img src="{escape(thumbnail, quote=True)}" alt="Item photo">{boxes}</div>'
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
    for start in range(0, len(items), columns):
        row = st.columns(columns, gap="medium")
        for column, item in zip(row, items[start : start + columns], strict=False):
            with column, st.container(key=f"fbcard-{key}-{item.id}"):
                item_card(item)
                if st.button("View details", key=f"{key}-{item.id}", width="stretch"):
                    chosen = item.id
    return chosen
