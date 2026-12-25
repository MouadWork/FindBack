"""The look shared by the server-rendered sign-in pages (``auth_email``, ``auth_dev``).

Everything is inline (CSS and SVG), because the pages' CSP allows no other source; there is
no script and no image request. Values from a request are escaped here, in ``render``.
"""

import html
from urllib.parse import parse_qs

from fastapi import Request

from findback_backend.api.errors import INVALID_REQUEST, ApiError

FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"


async def form_fields(request: Request, names: frozenset[str]) -> dict[str, str]:
    """The posted form: exactly ``names``, once each. Anything else is ``400``.

    Parsed by hand, so no multipart dependency is needed.
    """
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != FORM_CONTENT_TYPE:
        raise ApiError(INVALID_REQUEST)
    try:
        text = (await request.body()).decode("utf-8")
        parsed = parse_qs(text, keep_blank_values=True, strict_parsing=True, max_num_fields=8)
    except (UnicodeDecodeError, ValueError):
        raise ApiError(INVALID_REQUEST) from None
    if set(parsed) != names or any(len(values) != 1 for values in parsed.values()):
        raise ApiError(INVALID_REQUEST)
    return {name: values[0] for name, values in parsed.items()}


def page_csp(frontend_origin: str) -> str:
    """The form page's CSP: the post goes to 'self', its 303 to the frontend origin."""
    return (
        f"default-src 'none'; style-src 'unsafe-inline'; form-action 'self' {frontend_origin}; "
        "frame-ancestors 'none'; base-uri 'none'"
    )


# The page's look follows the Streamlit design system (``findback_frontend.ui.theme``):
# same palette, radii, shadows and system fonts. Everything is inline (CSS and SVG)
# because the CSP allows no other source; there is no script and no image request.
STYLE = """
:root{--ink:#0b1220;--ink2:#1e293b;--muted:#5b6678;--line:#d3dbe7;--bg:#f5f7fb;
--navy:#0c1a3a;--primary:#2f5bea;--primary-dark:#2347c4;--soft:#eef2ff;--danger:#c23049;
--danger-soft:#fdecef;--warn:#9a5b00;--warn-soft:#fff4e0;--ring:0 0 0 3px rgba(47,91,234,.22)}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{font-family:"Segoe UI",Inter,system-ui,-apple-system,Roboto,"Helvetica Neue",Arial,
sans-serif;color:var(--ink);background:var(--bg);display:grid;
grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);min-height:100vh}
.side{position:relative;overflow:hidden;color:#fff;padding:3rem 3.4rem;display:flex;
flex-direction:column;justify-content:space-between;
background:radial-gradient(80% 70% at 100% 0%,rgba(122,162,255,.45) 0%,transparent 60%),
linear-gradient(140deg,#0c1a3a 0%,#15306b 60%,#2347c4 125%)}
.side::after{content:"";position:absolute;right:-90px;bottom:-110px;width:340px;height:340px;
border-radius:50%;border:48px solid rgba(255,255,255,.06)}
.brand{display:flex;align-items:center;gap:.8rem;color:inherit;text-decoration:none}
.logo{width:44px;height:44px;border-radius:13px;display:grid;place-items:center;flex:none;
background:linear-gradient(135deg,#7aa2ff 0%,#2f5bea 60%,#2347c4 100%);
box-shadow:0 8px 20px -8px rgba(122,162,255,.8)}
.logo svg{width:22px;height:22px}
.name{font-weight:800;font-size:1.25rem;letter-spacing:-.01em;line-height:1.1}
.tag{color:#93a3c0;font-size:.78rem}
.pitch h2{font-size:2.1rem;line-height:1.15;letter-spacing:-.03em;margin:0 0 .8rem;
font-weight:800;max-width:26rem}
.pitch p{color:#d9e3f7;margin:0 0 1.6rem;max-width:28rem;line-height:1.55}
.points{list-style:none;margin:0;padding:0;display:grid;gap:.7rem;position:relative;z-index:1}
.points li{display:flex;gap:.7rem;align-items:flex-start;color:#e5ecfa;font-size:.95rem}
.points svg{width:20px;height:20px;flex:none;margin-top:.1rem;color:#a9c2ff}
.small{color:#93a3c0;font-size:.8rem;position:relative;z-index:1}
main{display:grid;place-items:center;padding:2.5rem 1.5rem}
.card{width:100%;max-width:27rem;background:#fff;border:1px solid #e3e8f0;border-radius:22px;
padding:2.3rem 2.2rem 2rem;box-shadow:0 2px 6px rgba(12,26,58,.05),
0 22px 40px -18px rgba(12,26,58,.3);animation:rise .38s cubic-bezier(.2,.7,.2,1) both}
@keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.mobile-brand{display:none;margin-bottom:1.4rem;color:var(--ink)}
.mobile-brand .tag{color:var(--muted)}
.dev{display:inline-flex;align-items:center;gap:.4rem;font-size:.72rem;font-weight:700;
letter-spacing:.08em;text-transform:uppercase;color:var(--warn);background:var(--warn-soft);
border:1px solid #f3d9a8;border-radius:999px;padding:.28rem .7rem;margin-bottom:1.1rem}
.dev svg{width:14px;height:14px}
h1{font-size:1.85rem;letter-spacing:-.02em;margin:0 0 .4rem;font-weight:800}
.lead{color:var(--muted);margin:0 0 1.5rem;line-height:1.5}
label{display:block;font-weight:600;font-size:.86rem;color:var(--ink2);margin:0 0 1.05rem}
input{display:block;width:100%;margin-top:.4rem;font:inherit;font-size:.98rem;color:var(--ink);
padding:.72rem .85rem;border:1.5px solid var(--line);border-radius:10px;background:#fff;
transition:border-color .15s,box-shadow .15s}
input:hover{border-color:#b8c3d6}
input:focus{outline:none;border-color:var(--primary);box-shadow:var(--ring)}
button{width:100%;display:flex;align-items:center;justify-content:center;gap:.5rem;
margin-top:.4rem;font:inherit;font-weight:700;font-size:1rem;color:#fff;cursor:pointer;
padding:.8rem 1rem;border-radius:10px;border:1px solid var(--primary-dark);
background:linear-gradient(180deg,#3a66f0 0%,#2f5bea 55%,#2347c4 100%);
box-shadow:0 1px 0 rgba(255,255,255,.18) inset,0 10px 20px -10px rgba(47,91,234,.85);
transition:transform .12s,box-shadow .15s,filter .15s}
button:hover{filter:brightness(1.06)}
button:active{transform:translateY(1px) scale(.995)}
button:focus-visible{outline:none;box-shadow:var(--ring)}
button svg{width:18px;height:18px}
.error{display:flex;gap:.6rem;align-items:flex-start;color:var(--danger);
background:var(--danger-soft);border:1px solid #f5c2cc;border-radius:12px;
padding:.75rem .9rem;margin:0 0 1.2rem;font-size:.92rem;font-weight:600}
.error svg{width:18px;height:18px;flex:none;margin-top:.05rem}
.hint{color:var(--muted);font-size:.84rem;line-height:1.5;margin:1.3rem 0 0;padding-top:1.1rem;
border-top:1px solid #e3e8f0}
.back{display:inline-flex;align-items:center;gap:.35rem;margin-top:1.1rem;font-size:.88rem;
font-weight:600;color:var(--primary);text-decoration:none}
.back:hover{text-decoration:underline}
.back svg{width:16px;height:16px}
.notice{display:flex;gap:.6rem;align-items:flex-start;color:#0f5f3f;background:#e8f7ef;
border:1px solid #bfe6d1;border-radius:12px;padding:.75rem .9rem;margin:0 0 1.2rem;
font-size:.92rem;font-weight:600}
.notice svg{width:18px;height:18px;flex:none;margin-top:.05rem}
label small{display:block;font-weight:400;color:var(--muted);margin-top:.35rem}
.row{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;margin-top:1.1rem;
font-size:.9rem;color:var(--muted)}
.row a,.demo a{color:var(--primary);font-weight:600;text-decoration:none}
.row a:hover,.demo a:hover{text-decoration:underline}
a:focus-visible{outline:none;box-shadow:var(--ring);border-radius:6px}
.or{display:flex;align-items:center;gap:.8rem;color:var(--muted);font-size:.82rem;
margin:1.2rem 0}
.or::before,.or::after{content:"";flex:1;border-top:1px solid #e3e8f0}
.google{display:flex;align-items:center;justify-content:center;gap:.6rem;font-weight:600;
color:var(--ink2);text-decoration:none;border:1.5px solid var(--line);border-radius:10px;
padding:.72rem 1rem;background:#fff}
.google:hover{border-color:var(--primary);color:var(--primary)}
.google svg{width:18px;height:18px}
.demo{margin:1.2rem 0 0;padding:.8rem .9rem;border-radius:12px;background:var(--soft);
font-size:.86rem;line-height:1.5;color:var(--ink2)}
.person{margin-top:.6rem}
.person button{margin:0;color:var(--ink2);background:#fff;border:1.5px solid var(--line);
box-shadow:none;font-size:.95rem;padding:.68rem 1rem}
.person button:hover{border-color:var(--primary);color:var(--primary);filter:none}
.person button:focus-visible{box-shadow:var(--ring)}
@media (max-width:860px){body{grid-template-columns:1fr}.side{display:none}
.mobile-brand{display:flex}main{align-items:start;padding:2rem 1rem}}
@media (max-width:420px){.card{padding:1.7rem 1.3rem 1.5rem;border-radius:18px}
h1{font-size:1.55rem}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""


def icon(paths: str) -> str:
    """An inline line icon (trusted constant markup)."""
    return (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>'
    )


LOGO = icon('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>').replace(
    'stroke="currentColor"', 'stroke="#fff"'
)
CHECK = icon('<path d="M20 6 9 17l-5-5"/>')
SHIELD = icon('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>')
LOGIN = icon(
    '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="m10 17 5-5-5-5"/>'
    '<path d="M15 12H3"/>'
)
ALERT = icon('<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>')
WRENCH = icon(  # kept for a development badge, currently not shown
    '<path d="M14.7 6.3a4 4 0 0 0 5 5L22 14l-8 8-2.3-2.3a4 4 0 0 0-5-5L2 10l8-8 2.3 2.3Z"/>'
)
MAIL = icon('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>')
GOOGLE = (
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path fill="#4285F4" d="M22.5 12.3c0-.8-.1-1.5-.2-2.3H12v4.3h5.9a5 5 0 0 1-2.2 3.3v2.8h3.6'
    'c2.1-1.9 3.2-4.8 3.2-8.1Z"/><path fill="#34A853" d="M12 23c3 0 5.5-1 7.3-2.6l-3.6-2.8c-1 '
    '.7-2.2 1-3.7 1-2.9 0-5.3-1.9-6.2-4.5H2.1v2.9A11 11 0 0 0 12 23Z"/><path fill="#FBBC05" '
    'd="M5.8 14.1a6.6 6.6 0 0 1 0-4.2V7H2.1a11 11 0 0 0 0 9.9l3.7-2.8Z"/><path fill="#EA4335" '
    'd="M12 5.4c1.6 0 3 .6 4.2 1.6l3.2-3.1A11 11 0 0 0 2.1 7l3.7 2.9C6.7 7.3 9.1 5.4 12 5.4Z"/>'
    "</svg>"
)
ARROW = icon('<path d="M19 12H5M12 19l-7-7 7-7"/>')

_SIDE = (
    """<aside class="side">
<a class="brand" href="{home}"><span class="logo">"""
    + LOGO
    + """</span><span><span class="name">FindBack</span><br>
<span class="tag">Lost &amp; found, everywhere</span></span></a>
<div class="pitch">
<h2>Lost something? Let&rsquo;s get it back.</h2>
<p>Report lost and found items, compare details and talk safely with the finder.</p>
<ul class="points">
<li>"""
    + CHECK
    + """<span>Private details stay hidden from other people.</span></li>
<li>"""
    + CHECK
    + """<span>Owners prove an item is theirs before any hand-over.</span></li>
<li>"""
    + SHIELD
    + """<span>Photos are reviewed before anyone sees them.</span></li>
</ul>
</div>
<div class="small">&copy; FindBack</div>
</aside>"""
)


def message(text: str, *, good: bool = False) -> str:
    """An error (or, with ``good``, a confirmation) shown above the form. Markup."""
    if not text:
        return ""
    kind, role, mark = ("notice", "status", CHECK) if good else ("error", "alert", ALERT)
    return f'<p class="{kind}" role="{role}">{mark}<span>{html.escape(text)}</span></p>\n'


def render(*, title: str, heading: str, lead: str, body: str, home: str) -> str:
    """The whole page. ``body`` is trusted markup; everything else is escaped here."""
    home = html.escape(home, quote=True)
    brand = (
        f'<a class="brand mobile-brand" href="{home}"><span class="logo">{LOGO}</span>'
        '<span><span class="name">FindBack</span><br>'
        '<span class="tag">Lost &amp; found, everywhere</span></span></a>'
    )
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="utf-8">'
        '<meta name="referrer" content="same-origin">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n"
        + _SIDE.replace("{home}", home)
        + f'\n<main>\n<div class="card">\n{brand}\n<h1>{html.escape(heading)}</h1>\n'
        f'<p class="lead">{html.escape(lead)}</p>\n{body}\n'
        f'<a class="back" href="{home}">{ARROW}Back to FindBack</a>\n'
        "</div>\n</main>\n</body>\n</html>\n"
    )
