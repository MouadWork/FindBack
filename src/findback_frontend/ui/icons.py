"""Small line icons, drawn by CSS masks so they take the colour of the text around them.

``st.html`` removes inline ``<svg>``, so each icon is a ``<span>`` whose shape comes
from a data-URL mask in :data:`ICON_CSS`. Trusted constant markup: no user text here.
"""

from typing import Final
from urllib.parse import quote

_SHAPES: dict[str, str] = {}


def _svg(name: str, paths: str) -> str:
    _SHAPES[name] = paths
    return f'<span class="fb-i fb-i-{name}" aria-hidden="true"></span>'


def _mask(paths: str) -> str:
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
        "stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
        f"{paths}</svg>"
    )
    return f'url("data:image/svg+xml,{quote(svg)}")'


SEARCH: Final = _svg("search", '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>')
PIN: Final = _svg(
    "pin",
    '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
)
CALENDAR: Final = _svg(
    "calendar", '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>'
)
PALETTE: Final = _svg(
    "palette",
    '<circle cx="12" cy="12" r="9"/><circle cx="8" cy="10" r="1.2"/>'
    '<circle cx="12" cy="7.5" r="1.2"/><circle cx="16" cy="10" r="1.2"/>'
    '<path d="M12 21a3 3 0 0 1 0-6h2"/>',
)
TAG: Final = _svg(
    "tag",
    '<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z"/>'
    '<circle cx="7.5" cy="7.5" r="1.5"/>',
)
USER: Final = _svg("user", '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>')
SHIELD: Final = _svg(
    "shield", '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>'
)
LOCK: Final = _svg(
    "lock", '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
)
IMAGE: Final = _svg(
    "image",
    '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/>'
    '<path d="m21 15-5-5L5 21"/>',
)
EYE_OFF: Final = _svg(
    "eye-off",
    '<path d="M3 3l18 18"/><path d="M10.6 5.1A10 10 0 0 1 12 5c6 0 10 7 10 7a17 17 0 0 1-3 3.7"/>'
    '<path d="M6.6 6.6A17 17 0 0 0 2 12s4 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/>'
    '<path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
)
CARD: Final = _svg(
    "card", '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20M6 15h4"/>'
)
CHECK: Final = _svg("check", '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/>')
CPU: Final = _svg(
    "cpu",
    '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6"/>'
    '<path d="M9 2v3M15 2v3M9 19v3M15 19v3M19 9h3M19 15h3M2 9h3M2 15h3"/>',
)
BOX: Final = _svg("box", '<path d="M21 8 12 3 3 8v8l9 5 9-5Z"/><path d="m3 8 9 5 9-5M12 13v8"/>')
HELP: Final = _svg("help", '<circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5h.01"/>')
SERVER: Final = _svg(
    "server",
    '<rect x="3" y="4" width="18" height="7" rx="2"/>'
    '<rect x="3" y="13" width="18" height="7" rx="2"/>'
    '<path d="M7 7.5h.01M7 16.5h.01"/>',
)
UPLOAD: Final = _svg(
    "upload",
    '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
)
RETURN: Final = _svg("return", '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>')
LINK: Final = _svg(
    "link",
    '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
    '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
)
BELL: Final = _svg(
    "bell",
    '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/>'
    '<path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
)
CHAT: Final = _svg(
    "chat", '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'
)
SPARK: Final = _svg(
    "spark",
    '<path d="m12 3 1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/>',
)
SCAN: Final = _svg(
    "scan",
    '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
    '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
    '<rect x="7" y="7" width="10" height="10" rx="1"/>',
)
ALERT: Final = _svg(
    "alert",
    '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>'
    '<path d="M12 9v4"/><path d="M12 17h.01"/>',
)
CLOCK: Final = _svg("clock", '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>')
HOME: Final = _svg("home", '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>')
ARROW: Final = _svg("arrow", '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>')
LOGIN: Final = _svg(
    "login",
    '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="m10 17 5-5-5-5M15 12H3"/>',
)
LOGOUT: Final = _svg(
    "logout",
    '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5M21 12H9"/>',
)

ICON_CSS: Final = "\n".join(
    f".fb-i-{name} {{ -webkit-mask-image: {_mask(paths)}; mask-image: {_mask(paths)}; }}"
    for name, paths in _SHAPES.items()
)
