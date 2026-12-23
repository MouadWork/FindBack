"""FindBack's design system: tokens and one stylesheet (plain CSS, no JavaScript).

Tokens (colour, type, space, radius, elevation) are CSS custom properties, so every
component below takes its look from the same few values. Colours, fonts and radii that
Streamlit sets itself live in ``.streamlit/config.toml`` and use the same palette.

Layers, in order: tokens, page frame and type, app shell (sidebar, app bar, footer),
Streamlit widgets, FindBack components, page patterns, responsive rules, reduced motion.
Every class name used by the views is kept stable: tests and markup depend on them.
"""

from typing import Final

import streamlit as st

from findback_frontend.ui.icons import ICON_CSS

# --- tokens (also used by Python markup, e.g. detection outlines) -------------------
INK: Final = "#0b1220"
NAVY: Final = "#0c1a3a"
NAVY_2: Final = "#14254d"
PRIMARY: Final = "#2f5bea"
PRIMARY_DARK: Final = "#2347c4"
PRIMARY_SOFT: Final = "#eef2ff"
SUCCESS: Final = "#0f7b55"
SUCCESS_SOFT: Final = "#e6f6ef"
DANGER: Final = "#c23049"
DANGER_SOFT: Final = "#fdecef"
WARNING: Final = "#9a5b00"
WARNING_SOFT: Final = "#fff4e0"
DETECTION: Final = "#14b8a6"  # outlines of detected objects: distinct from the blue brand
# Kept for older imports.
BLUE: Final = PRIMARY
SKY: Final = PRIMARY_SOFT

_CSS: Final = f"""
<style>
:root {{
  --fb-ink: {INK}; --fb-ink-2: #1e293b; --fb-muted: #5b6678; --fb-faint: #8a94a6;
  --fb-line: #e3e8f0; --fb-line-2: #d3dbe7; --fb-bg: #f5f7fb; --fb-surface: #fff;
  --fb-navy: {NAVY}; --fb-navy-2: {NAVY_2};
  --fb-primary: {PRIMARY}; --fb-primary-dark: {PRIMARY_DARK}; --fb-primary-soft: {PRIMARY_SOFT};
  --fb-blue: {PRIMARY}; --fb-sky: {PRIMARY_SOFT};
  --fb-success: {SUCCESS}; --fb-success-soft: {SUCCESS_SOFT};
  --fb-danger: {DANGER}; --fb-danger-soft: {DANGER_SOFT};
  --fb-warning: {WARNING}; --fb-warning-soft: {WARNING_SOFT};
  --fb-detect: {DETECTION};
  --fb-radius-sm: 10px; --fb-radius: 16px; --fb-radius-lg: 22px; --fb-pill: 999px;
  --fb-space-1: .25rem; --fb-space-2: .5rem; --fb-space-3: .75rem; --fb-space-4: 1rem;
  --fb-space-5: 1.5rem; --fb-space-6: 2rem; --fb-space-7: 3rem;
  --fb-text-xs: .74rem; --fb-text-sm: .86rem; --fb-text-md: .95rem; --fb-text-lg: 1.1rem;
  --fb-text-xl: 1.35rem; --fb-text-2xl: 1.85rem; --fb-text-3xl: 2.3rem;
  --fb-shadow-sm: 0 1px 2px rgba(12,26,58,.05);
  --fb-shadow: 0 1px 2px rgba(12,26,58,.04), 0 6px 18px -8px rgba(12,26,58,.12);
  --fb-shadow-lg: 0 2px 6px rgba(12,26,58,.05), 0 22px 40px -18px rgba(12,26,58,.30);
  --fb-ring: 0 0 0 3px rgba(47,91,234,.22);
  --fb-ease: cubic-bezier(.2,.7,.2,1);
}}

/* ===== page frame and type ===== */
[data-testid="stMainBlockContainer"] {{ max-width: 1280px; padding: 1.6rem 2.4rem 3rem; }}
header[data-testid="stHeader"] {{ background: transparent; height: 2.6rem; }}
[data-testid="stAppViewContainer"] {{ background:
  radial-gradient(1200px 400px at 85% -120px, rgba(47,91,234,.07), transparent 70%),
  var(--fb-bg); }}
[data-testid="stText"] {{ font-family: inherit; white-space: pre-wrap; color: var(--fb-ink-2);
  font-size: var(--fb-text-md); line-height: 1.6; }}
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li {{
  line-height: 1.6; color: var(--fb-ink-2); }}
/* A button's label is markdown, so the rule above would paint it dark on every button
   (found in Chrome, 2026-12-17: dark text on the blue primary buttons, and an invisible
   "Sign out" in the dark sidebar). Labels take the colour their button rule sets. */
[data-testid^="stBaseButton"] [data-testid="stMarkdownContainer"] p,
[data-testid^="stBaseLinkButton"] [data-testid="stMarkdownContainer"] p {{ color: inherit; }}
[data-testid="stWidgetLabel"] p {{ font-weight: 600; color: var(--fb-ink-2);
  font-size: var(--fb-text-sm); }}
[data-testid="stCaptionContainer"] {{ color: var(--fb-muted); font-size: var(--fb-text-sm); }}
:focus-visible {{ outline: none; box-shadow: var(--fb-ring) !important; border-radius: 8px; }}
.fb-i {{ display: inline-block; width: 1em; height: 1em; flex: none; vertical-align: -0.15em;
  background-color: currentColor; -webkit-mask: no-repeat center / contain;
  mask: no-repeat center / contain; }}
{ICON_CSS}

/* ===== app shell: sidebar ===== */
[data-testid="stSidebar"] {{
  background: radial-gradient(140% 50% at 0% 0%, rgba(47,91,234,.35) 0%, transparent 55%),
              linear-gradient(180deg, {NAVY} 0%, #0f1f45 60%, {NAVY_2} 100%);
}}
[data-testid="stSidebarUserContent"] {{ padding-top: .2rem; }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {{
  border-radius: var(--fb-radius-sm); padding: .45rem .7rem; margin: 1px 0;
  transition: background .15s var(--fb-ease);
}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {{
  background: rgba(255,255,255,.07); }}
[data-testid="stSidebar"] .st-key-fb-nav-current [data-testid="stPageLink-NavLink"] {{
  background: rgba(255,255,255,.12); box-shadow: inset 3px 0 0 #7aa2ff; }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p,
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] span {{
  color: #c3cee3; font-weight: 500; font-size: .92rem; }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover p,
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover span,
[data-testid="stSidebar"] .st-key-fb-nav-current [data-testid="stPageLink-NavLink"] p,
[data-testid="stSidebar"] .st-key-fb-nav-current [data-testid="stPageLink-NavLink"] span {{
  color: #fff; }}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {{ color: #93a3c0; }}
[data-testid="stSidebar"] [data-testid="stText"] {{ color: #fff; font-weight: 600; }}
.fb-brand {{ display: flex; align-items: center; gap: .75rem; padding: .1rem 0 1.1rem .2rem; }}
.fb-logo {{
  width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center;
  background: linear-gradient(135deg, #7aa2ff 0%, {PRIMARY} 60%, {PRIMARY_DARK} 100%);
  color: #fff; font-size: 1.2rem; box-shadow: 0 8px 20px -8px rgba(122,162,255,.8);
}}
.fb-brand .name {{ color: #fff; font-weight: 800; font-size: 1.2rem; letter-spacing: -.01em;
  line-height: 1.1; }}
.fb-brand .tag {{ color: #93a3c0; font-size: .76rem; }}
.fb-side-label {{ color: #7486a8; font-size: .68rem; font-weight: 700; letter-spacing: .14em;
  text-transform: uppercase; margin: .9rem 0 .3rem .7rem; }}
.fb-side-rule {{ border-top: 1px solid rgba(255,255,255,.09); margin: 1rem 0 .6rem 0; }}
.fb-avatar {{
  width: 38px; height: 38px; border-radius: 50%; display: grid; place-items: center;
  background: linear-gradient(135deg, #7aa2ff, {PRIMARY}); color: #fff; font-weight: 700;
  box-shadow: 0 0 0 2px rgba(255,255,255,.15);
}}
.fb-me {{ display: flex; align-items: center; gap: .75rem; padding: .1rem .2rem .4rem; }}
.fb-me .fb-avatar {{ flex: none; }}
.fb-me small {{ display: block; color: #93a3c0; font-size: .76rem; line-height: 1.3; }}
.fb-me b {{ display: block; color: #fff; font-size: .98rem; line-height: 1.3;
  overflow-wrap: anywhere; }}
.fb-count {{ display: inline-grid; place-items: center; min-width: 1.35rem; height: 1.35rem;
  padding: 0 .35rem; border-radius: var(--fb-pill); background: #ef4466; color: #fff;
  font-size: .72rem; font-weight: 800; }}

/* ===== app shell: app bar, breadcrumb, footer ===== */
.fb-crumbs {{ display: flex; align-items: center; gap: .4rem; color: var(--fb-faint);
  font-size: var(--fb-text-xs); font-weight: 600; letter-spacing: .04em; margin-bottom: .55rem;
  text-transform: uppercase; }}
.fb-crumbs .sep {{ opacity: .55; }}
.fb-crumbs .here {{ color: var(--fb-primary); }}
.fb-head {{ display: flex; align-items: center; gap: 1rem; margin: 0 0 1.5rem 0; }}
.fb-head .chip {{
  width: 50px; height: 50px; border-radius: 14px; display: grid; place-items: center; flex: none;
  background: linear-gradient(135deg, {NAVY} 0%, {PRIMARY} 130%); color: #fff; font-size: 1.35rem;
  box-shadow: 0 12px 24px -14px rgba(12,26,58,.9);
}}
.fb-head h1 {{ font-size: var(--fb-text-2xl); font-weight: 800; color: var(--fb-ink); margin: 0;
  padding: 0; letter-spacing: -.025em; line-height: 1.15; }}
.fb-head p {{ margin: .2rem 0 0 0; color: var(--fb-muted); font-size: var(--fb-text-md); }}
.fb-footer {{ margin-top: 3rem; padding-top: 1.2rem; border-top: 1px solid var(--fb-line);
  display: flex; flex-wrap: wrap; gap: .4rem 1.4rem; justify-content: space-between;
  color: var(--fb-faint); font-size: var(--fb-text-xs); }}
.fb-footer b {{ color: var(--fb-muted); }}

/* ===== Streamlit widgets ===== */
[data-testid="stBaseButton-primary"], [data-testid="stBaseLinkButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"] {{
  background: linear-gradient(180deg, #3a66f0 0%, {PRIMARY} 55%, {PRIMARY_DARK} 100%);
  border: 1px solid {PRIMARY_DARK}; font-weight: 600; color: #fff;
  box-shadow: 0 1px 0 rgba(255,255,255,.18) inset, 0 8px 18px -10px rgba(47,91,234,.8);
  transition: transform .12s var(--fb-ease), box-shadow .12s var(--fb-ease);
}}
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseLinkButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover {{
  transform: translateY(-1px); color: #fff;
  box-shadow: 0 1px 0 rgba(255,255,255,.18) inset, 0 14px 24px -12px rgba(47,91,234,.85);
}}
[data-testid="stBaseButton-primary"]:disabled,
[data-testid="stBaseButton-primaryFormSubmit"]:disabled {{
  background: #b9c5e4; border-color: #b9c5e4; box-shadow: none; color: #fff; transform: none; }}
[data-testid="stBaseButton-secondary"], [data-testid="stBaseLinkButton-secondary"],
[data-testid="stBaseButton-secondaryFormSubmit"] {{
  background: #fff; font-weight: 600; color: var(--fb-ink-2); border-color: var(--fb-line-2);
  box-shadow: var(--fb-shadow-sm);
}}
[data-testid="stBaseButton-secondary"]:hover,
[data-testid="stBaseButton-secondaryFormSubmit"]:hover {{
  border-color: var(--fb-primary); color: var(--fb-primary); background: #fbfcff; }}
[data-testid="stBaseButton-tertiary"] {{ color: var(--fb-primary); font-weight: 600; }}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"],
[data-testid="stSidebar"] [data-testid="stBaseLinkButton-secondary"] {{
  background: rgba(255,255,255,.06); color: #fff; border-color: rgba(255,255,255,.16);
  box-shadow: none;
}}
/* Same-tab sign-in and sign-out links (components.auth_link), drawn like the buttons. */
a.fb-authlink {{ display: inline-flex; align-items: center; justify-content: center;
  gap: .5rem; min-height: 2.5rem; padding: .45rem 1rem; border-radius: var(--fb-radius-sm);
  font-weight: 600; text-decoration: none; border: 1px solid transparent; }}
a.fb-authlink.stretch {{ display: flex; width: 100%; }}
a.fb-authlink.primary {{ color: #fff; border-color: {PRIMARY_DARK};
  background: linear-gradient(180deg, #3a66f0 0%, {PRIMARY} 55%, {PRIMARY_DARK} 100%);
  box-shadow: 0 1px 0 rgba(255,255,255,.18) inset, 0 8px 18px -10px rgba(47,91,234,.8); }}
a.fb-authlink.primary:hover {{ color: #fff; text-decoration: none; }}
a.fb-authlink.secondary {{ color: var(--fb-ink-2); background: #fff;
  border-color: var(--fb-line-2); }}
a.fb-authlink.secondary:hover {{ color: var(--fb-primary); border-color: var(--fb-primary);
  text-decoration: none; }}
[data-testid="stSidebar"] a.fb-authlink.secondary {{ color: #fff;
  background: rgba(255,255,255,.06); border-color: rgba(255,255,255,.16); }}
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {{
  border-radius: var(--fb-radius-sm); }}
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within,
[data-baseweb="select"] > div:focus-within {{ box-shadow: var(--fb-ring);
  border-color: var(--fb-primary); }}
.st-key-fb-search [data-baseweb="input"] {{ border-radius: 14px;
  border: 1.5px solid var(--fb-line-2); box-shadow: var(--fb-shadow); background: #fff; }}
.st-key-fb-search input {{ font-size: 1.05rem; }}
.st-key-fb-search [data-baseweb="base-input"] {{ padding-top: .5rem; padding-bottom: .5rem; }}
.st-key-fb-search [data-testid="stTextInputIcon"] {{ color: var(--fb-primary); font-size: 1.3rem; }}
[data-testid="stFileUploaderDropzone"] {{ border: 1.5px dashed #b7c6e2; background: #f8faff;
  border-radius: 14px; transition: border-color .15s, background .15s; }}
[data-testid="stFileUploaderDropzone"]:hover {{ border-color: var(--fb-primary);
  background: var(--fb-primary-soft); }}
[data-testid="stAlertContainer"] {{ border-radius: 12px; }}
[data-testid="stExpander"] details {{ border-radius: 12px; border-color: var(--fb-line);
  background: #fbfcfe; }}
[data-testid="stExpander"] summary p {{ font-weight: 600; color: var(--fb-ink-2); }}
[data-testid="stTabs"] [data-baseweb="tab-list"] {{ gap: .25rem;
  border-bottom: 1px solid var(--fb-line); }}
[data-testid="stTabs"] [data-baseweb="tab"] {{ font-weight: 600; padding: .5rem .9rem;
  border-radius: 10px 10px 0 0; }}
[data-testid="stTabs"] [aria-selected="true"] {{ color: var(--fb-primary); }}
div[role="dialog"] {{ border-radius: var(--fb-radius-lg); }}
[data-testid="stToast"] {{ border-radius: 14px; box-shadow: var(--fb-shadow-lg); }}
[data-testid="stForm"] {{ border: none; padding: 0; }}
[data-testid="stChatMessage"] {{ border-radius: 14px; }}
[class*="st-key-fbmsg-"] [data-testid="stChatMessage"] {{
  width: fit-content; max-width: min(34rem, 88%); padding: .65rem .95rem;
  background: #f1f4fa; border: 1px solid var(--fb-line);
}}
[class*="st-key-fbmsg-them"] [data-testid="stChatMessage"] {{ border-bottom-left-radius: 4px; }}
[class*="st-key-fbmsg-me"] [data-testid="stChatMessage"] {{
  margin-left: auto; background: #e8eeff; border-color: #cbd8ff; border-bottom-right-radius: 4px;
}}
.fb-chat-head {{ display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .75rem; }}
.fb-chat-head h2 {{ margin: 0; padding: 0; font-size: 1.3rem; font-weight: 750; }}
.fb-chat-head p {{ flex-basis: 100%; margin: 0; color: #5b6678; font-size: .9rem; }}

/* ===== surfaces (keyed Streamlit containers) ===== */
[class*="st-key-fbpanel"] {{
  background: var(--fb-surface); border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius); padding: 1.35rem 1.5rem; box-shadow: var(--fb-shadow);
}}
[class*="st-key-fbcard"] {{
  background: var(--fb-surface); border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius); padding: 0 0 1rem 0; box-shadow: var(--fb-shadow);
  overflow: hidden; height: 100%;
  transition: transform .18s var(--fb-ease), box-shadow .18s var(--fb-ease), border-color .18s;
}}
[class*="st-key-fbcard"]:hover {{ transform: translateY(-3px); box-shadow: var(--fb-shadow-lg);
  border-color: #c7d4ee; }}
[class*="st-key-fbcard"] [data-testid="stButton"] {{ padding: 0 1rem; }}
[class*="st-key-fbcard"] > [data-testid="stElementContainer"]:last-child {{ margin-top: auto; }}
[class*="st-key-fbmatch"] {{
  background: #fff; border: 1px solid var(--fb-line); border-left: 4px solid var(--fb-primary);
  border-radius: 12px; padding: 1rem 1.2rem; box-shadow: var(--fb-shadow-sm);
}}
[class*="st-key-fbclaim"], [class*="st-key-fbnote"], [class*="st-key-fbchat"] {{
  background: var(--fb-surface); border: 1px solid var(--fb-line); border-radius: 14px;
  padding: 1.05rem 1.2rem; box-shadow: var(--fb-shadow-sm); margin-bottom: .2rem;
}}
[class*="st-key-fbclaim"] [data-testid="stText"]:first-of-type {{ font-weight: 700;
  font-size: 1.02rem; color: var(--fb-ink); }}
[class*="st-key-fbfacts"] [data-testid="stText"] {{ font-weight: 600; font-size: 1rem;
  color: var(--fb-ink); }}

/* ===== hero ===== */
.fb-hero {{
  position: relative; overflow: hidden; color: #fff; border-radius: 24px;
  padding: 2.2rem 2.5rem;
  background: radial-gradient(70% 130% at 100% 0%, rgba(122,162,255,.5) 0%, transparent 55%),
              linear-gradient(125deg, {NAVY} 0%, #15306b 55%, {PRIMARY_DARK} 120%);
  box-shadow: var(--fb-shadow-lg);
}}
.fb-hero.with-art {{ display: grid; grid-template-columns: 1.35fr 1fr; gap: 2.5rem;
  align-items: center; padding: 3rem 2.8rem; }}
.fb-hero-text {{ position: relative; z-index: 1; }}
.fb-eyebrow {{ display: inline-flex; align-items: center; gap: .4rem; font-size: .74rem;
  font-weight: 700; letter-spacing: .14em; text-transform: uppercase; color: #a9c2ff; }}
.fb-hero h1 {{ color: #fff; font-size: var(--fb-text-3xl); line-height: 1.1;
  margin: .55rem 0 .65rem 0; font-weight: 800; letter-spacing: -.03em; padding: 0; }}
.fb-hero.with-art h1 {{ font-size: 2.9rem; }}
.fb-hero p {{ color: #d9e3f7; font-size: 1.04rem; line-height: 1.6; margin: 0;
  max-width: 40rem; }}
.fb-hero-actions {{ display: flex; flex-wrap: wrap; gap: .7rem; margin-top: 1.5rem; }}
.fb-hero a.fb-authlink {{ min-height: 2.9rem; padding: .55rem 1.3rem; }}
.fb-hero a.fb-authlink.primary {{ background: #fff; border-color: #fff; color: {NAVY};
  box-shadow: 0 14px 28px -14px rgba(0,0,0,.7); }}
.fb-hero a.fb-authlink.primary:hover {{ background: #eaf0ff; color: {NAVY}; }}
.fb-hero a.fb-authlink.secondary {{ background: rgba(255,255,255,.08); color: #fff;
  border-color: rgba(255,255,255,.35); }}
.fb-hero a.fb-authlink.secondary:hover {{ background: rgba(255,255,255,.16); color: #fff; }}
.fb-hero-points {{ display: flex; flex-wrap: wrap; gap: .4rem 1.2rem; margin-top: 1.2rem;
  color: #c4d3f3; font-size: .86rem; font-weight: 600; }}
.fb-hero-points span {{ display: inline-flex; align-items: center; gap: .4rem; }}
.fb-hero-points .fb-i {{ color: #7fe3bd; }}
/* The landing illustration: two example reports and a possible match. */
.fb-art {{ position: relative; display: flex; flex-direction: column; gap: .8rem;
  max-width: 340px; width: 100%; margin-left: auto; }}
.fb-art .note {{ background: #fff; color: var(--fb-ink); border-radius: 16px;
  padding: .95rem 1.1rem; display: flex; flex-direction: column; gap: .35rem;
  align-items: flex-start; box-shadow: 0 24px 40px -22px rgba(0,0,0,.75); }}
.fb-art .note.lost {{ margin-right: 2.2rem; transform: rotate(-1.5deg); }}
.fb-art .note.found {{ margin-left: 2.2rem; transform: rotate(1.5deg); }}
.fb-art .note small {{ color: var(--fb-muted); display: inline-flex; align-items: center;
  gap: .35rem; font-size: .82rem; }}
.fb-art .link {{ align-self: center; display: inline-flex; align-items: center; gap: .45rem;
  background: #0f9d6b; color: #fff; font-weight: 700; font-size: .84rem;
  padding: .42rem .95rem; border-radius: var(--fb-pill); z-index: 1;
  box-shadow: 0 10px 22px -10px rgba(0,0,0,.7); }}
.fb-art .eg {{ align-self: flex-end; color: #a9c2ff; font-size: .7rem; font-weight: 700;
  letter-spacing: .12em; text-transform: uppercase; }}

/* ===== home: the three main choices, call to action ===== */
[class*="st-key-fbaction-"] {{ background: #fff; border: 1px solid #e6ebf3;
  border-radius: 18px; padding: 1.3rem 1.35rem; box-shadow: var(--fb-shadow); height: 100%;
  justify-content: space-between;
  transition: transform .18s var(--fb-ease), box-shadow .18s var(--fb-ease); }}
[class*="st-key-fbaction-"]:hover {{ transform: translateY(-2px);
  box-shadow: var(--fb-shadow-lg); }}
.st-key-fbactions {{ margin-top: .4rem; }}
.fb-action {{ display: flex; gap: .95rem; align-items: flex-start; }}
.fb-action .ico {{ width: 48px; height: 48px; border-radius: 14px; display: grid; flex: none;
  place-items: center; font-size: 1.4rem; }}
.fb-action h4 {{ margin: 0 0 .2rem; padding: 0; font-size: 1.1rem; font-weight: 750;
  color: var(--fb-ink); }}
.fb-action p {{ margin: 0; color: var(--fb-muted); font-size: .9rem; line-height: 1.5; }}
.st-key-fbcta {{ margin-top: 1.4rem; padding: 2.2rem 1.5rem; border-radius: 20px;
  text-align: center; border: 1px solid #d6e0fa;
  background: linear-gradient(180deg, #f3f6ff 0%, #e8eeff 100%); }}
.st-key-fbcta h3 {{ margin: 0; padding: 0; font-size: 1.4rem; font-weight: 800;
  letter-spacing: -.02em; color: var(--fb-ink); }}
.st-key-fbcta p {{ margin: .3rem 0 0; color: var(--fb-muted); }}
/* Rows of whole cards share one height. */
:is(.st-key-fbactions, [class*="st-key-fbgrid"]) [data-testid="stColumn"]
  [data-testid="stLayoutWrapper"] {{ flex: 1 1 auto; }}
:is([class*="st-key-fbstats"], [class*="st-key-fbtiles"]) [data-testid="stColumn"]
  :is([data-testid="stElementContainer"]:first-child, [data-testid="stHtml"], .fb-stat) {{
  flex: 1 1 auto; height: 100%; }}

/* ===== what each feature needs (privacy page) ===== */
.fb-features {{ background: #fff; border: 1px solid #e6ebf3; border-radius: 18px;
  box-shadow: var(--fb-shadow); overflow: hidden; }}
.fb-features .row {{ display: flex; align-items: flex-start; gap: 1rem; padding: 1.05rem 1.3rem;
  border-bottom: 1px solid var(--fb-line); }}
.fb-features .row:last-child {{ border-bottom: none; }}
.fb-features .ico {{ width: 38px; height: 38px; border-radius: 11px; display: grid; flex: none;
  place-items: center; background: var(--fb-primary-soft); color: var(--fb-primary); }}
.fb-features .txt {{ flex: 1; min-width: 0; }}
.fb-features h4 {{ margin: 0 0 .15rem; padding: 0; font-size: .98rem; font-weight: 700;
  color: var(--fb-ink); }}
.fb-features p {{ margin: 0; color: #4b5870; font-size: .88rem; line-height: 1.5; }}
.fb-features .fb-pill {{ flex: none; white-space: nowrap; }}

/* ===== short lead text inside a panel ===== */
.fb-lead {{ color: #475569; font-size: .93rem; line-height: 1.55; margin: 0; }}

/* ===== statistics ===== */
.fb-stat {{
  background: #fff; border: 1px solid var(--fb-line); border-radius: var(--fb-radius);
  padding: 1.15rem 1.25rem; box-shadow: var(--fb-shadow); display: flex; gap: 1rem;
  align-items: flex-start; min-height: 132px;
}}
.fb-stat .ico {{ width: 44px; height: 44px; border-radius: 12px; display: grid;
  place-items: center; font-size: 1.25rem; flex: none; }}
/* min-width 0 and overflow-wrap: a long label ("UNREAD NOTIFICATIONS") ran past the card
   edge at 768 px (Chrome, 2026-12-17); it now wraps inside the card. */
.fb-stat > div:last-child {{ min-width: 0; }}
.fb-stat .label {{ color: var(--fb-muted); font-size: var(--fb-text-xs); font-weight: 700;
  text-transform: uppercase; letter-spacing: .05em; line-height: 1.3; overflow-wrap: anywhere; }}
.fb-stat .value {{ color: var(--fb-ink); font-size: 2.05rem; font-weight: 800; line-height: 1.1;
  margin: .2rem 0; letter-spacing: -.03em; font-variant-numeric: tabular-nums; }}
.fb-stat .hint {{ color: var(--fb-faint); font-size: .82rem; }}
.tone-red .ico {{ background: var(--fb-danger-soft); color: var(--fb-danger); }}
.tone-green .ico {{ background: var(--fb-success-soft); color: var(--fb-success); }}
.tone-blue .ico {{ background: var(--fb-primary-soft); color: var(--fb-primary); }}
.tone-navy .ico {{ background: #e8ecf5; color: {NAVY}; }}
.tone-amber .ico {{ background: var(--fb-warning-soft); color: var(--fb-warning); }}

/* ===== section titles ===== */
.fb-section {{ display: flex; align-items: flex-end; justify-content: space-between;
  margin: 2.1rem 0 .9rem 0; }}
.fb-section h3 {{ margin: 0; padding: 0; font-size: var(--fb-text-xl); font-weight: 750;
  color: var(--fb-ink); letter-spacing: -.015em; }}
.fb-section p {{ margin: .2rem 0 0 0; color: var(--fb-muted); font-size: .92rem; }}
.fb-sub {{ display: flex; align-items: center; gap: .7rem; margin: 0 0 .9rem 0; }}
.fb-sub .num {{ width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center;
  background: var(--fb-primary-soft); color: var(--fb-primary); font-weight: 800; font-size: .9rem;
  flex: none; }}
.fb-sub h4 {{ margin: 0; padding: 0; font-size: 1.06rem; font-weight: 700; color: var(--fb-ink); }}
.fb-sub p {{ margin: 0; color: var(--fb-muted); font-size: .86rem; }}

/* ===== item cards ===== */
.fb-card {{ display: flex; flex-direction: column; }}
.fb-media {{ position: relative; height: 184px; background: #eef2f9; }}
.fb-media img {{ width: 100%; height: 184px; object-fit: cover; display: block; }}
.fb-media .over {{ position: absolute; top: .7rem; left: .7rem; right: .7rem; display: flex;
  flex-wrap: wrap; gap: .3rem; }}
.fb-noimg {{
  width: 100%; height: 100%; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: .45rem;
  background: radial-gradient(80% 80% at 50% 30%, #f6f8fd 0%, #e5ebf6 100%);
  color: #7b89a1; font-size: .76rem; font-weight: 600; letter-spacing: .05em;
  text-transform: uppercase;
}}
.fb-noimg span {{ width: 62px; height: 62px; border-radius: 50%; display: grid;
  place-items: center; background: #fff; font-size: 1.8rem; box-shadow: var(--fb-shadow); }}
.fb-body {{ padding: .95rem 1.1rem .3rem 1.1rem; }}
.fb-cat {{ color: var(--fb-primary); font-size: var(--fb-text-xs); font-weight: 700;
  letter-spacing: .07em; text-transform: uppercase; }}
.fb-body h4 {{ margin: .25rem 0 .35rem 0; padding: 0; color: var(--fb-ink); font-size: 1.06rem;
  font-weight: 700; line-height: 1.3; display: -webkit-box; -webkit-line-clamp: 2;
  -webkit-box-orient: vertical; overflow: hidden; }}
.fb-desc {{ color: #475569; font-size: .88rem; line-height: 1.45; min-height: 2.6em;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
.fb-meta {{ display: flex; align-items: center; gap: .4rem; color: var(--fb-muted);
  font-size: .82rem; margin-top: .4rem; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }}
.fb-meta .fb-i {{ color: #8c9bb5; }}
.fb-list div {{ display: flex; gap: .55rem; align-items: flex-start; color: #475569;
  font-size: .87rem; line-height: 1.45; margin: .55rem 0; }}
.fb-list .fb-i {{ color: var(--fb-primary); margin-top: .2rem; }}

/* ===== badges, pills, chips ===== */
.fb-badges {{ display: flex; flex-wrap: wrap; gap: .4rem; }}
.fb-badge {{ display: inline-flex; align-items: center; gap: .35rem; padding: .22rem .62rem;
  border-radius: var(--fb-pill); font-size: var(--fb-text-xs); font-weight: 700;
  letter-spacing: .02em; background: #fff; box-shadow: 0 1px 2px rgba(12,26,58,.12); }}
.fb-badge::before {{ content: ""; width: 7px; height: 7px; border-radius: 50%;
  background: currentColor; }}
.fb-lost {{ background: var(--fb-danger-soft); color: var(--fb-danger); }}
.fb-found {{ background: var(--fb-success-soft); color: var(--fb-success); }}
.fb-open {{ background: var(--fb-primary-soft); color: var(--fb-primary); }}
.fb-returned {{ background: #eef1f6; color: #475569; }}
.fb-demo {{ background: var(--fb-warning-soft); color: var(--fb-warning); }}
.fb-pill {{ display: inline-flex; align-items: center; gap: .3rem; margin-top: .6rem;
  padding: .2rem .6rem; border-radius: var(--fb-pill); background: var(--fb-warning-soft);
  color: var(--fb-warning); font-size: var(--fb-text-xs); font-weight: 700; }}
.fb-pill.tone-neutral {{ background: #eef1f6; color: #475569; }}
.fb-pill.tone-info {{ background: var(--fb-primary-soft); color: var(--fb-primary); }}
.fb-pill.tone-good {{ background: var(--fb-success-soft); color: var(--fb-success); }}
.fb-pill.tone-bad {{ background: var(--fb-danger-soft); color: var(--fb-danger); }}
.fb-pill.inline {{ margin-top: 0; }}
.fb-chips {{ display: flex; flex-wrap: wrap; gap: .4rem; margin: .3rem 0 .2rem 0; }}
.fb-chip {{ display: inline-flex; align-items: center; gap: .35rem; padding: .28rem .7rem;
  border-radius: var(--fb-pill); border: 1px solid #b8ece5; background: #effcf9;
  color: #0f6e64; font-size: .82rem; font-weight: 600; }}

/* ===== notes, callouts and empty states ===== */
/* The sign-in welcome card (components.sign_in_prompt). */
.fb-signin {{ text-align: center; padding: .6rem .4rem .9rem;
  animation: fb-rise .35s var(--fb-ease) both; }}
.fb-signin-ico {{ width: 3.2rem; height: 3.2rem; margin: 0 auto .9rem; border-radius: 16px;
  display: grid; place-items: center; font-size: 1.35rem; color: #fff;
  background: linear-gradient(135deg, #7aa2ff 0%, {PRIMARY} 60%, {PRIMARY_DARK} 100%);
  box-shadow: 0 10px 22px -10px rgba(47,91,234,.8); }}
.fb-signin h3 {{ font-size: var(--fb-text-xl); font-weight: 800; letter-spacing: -.02em;
  margin: 0 0 .35rem; padding: 0; color: var(--fb-ink); }}
.fb-signin p {{ color: var(--fb-muted); margin: 0 auto .4rem; max-width: 30rem;
  line-height: 1.55; }}
.fb-signin p.fb-signin-how {{ font-size: var(--fb-text-sm); color: var(--fb-faint); }}
.fb-signin-dev {{ display: inline-flex; align-items: center; gap: .4rem; margin-top: .5rem;
  font-size: var(--fb-text-xs); font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
  color: {WARNING}; background: {WARNING_SOFT}; border: 1px solid #f3d9a8;
  border-radius: var(--fb-pill); padding: .25rem .65rem; }}
.st-key-fbpanel-signin {{ max-width: 34rem; margin: 0 auto; }}
@keyframes fb-rise {{ from {{ opacity: 0; transform: translateY(8px); }}
  to {{ opacity: 1; transform: none; }} }}
.fb-note {{ display: flex; gap: .7rem; align-items: flex-start; background: #f4f7fe;
  border: 1px solid #dde6f8; border-radius: 12px; padding: .85rem 1rem; color: #23324a;
  font-size: .92rem; line-height: 1.5; }}
.fb-note .fb-i {{ color: var(--fb-primary); margin-top: .15rem; }}
.fb-note-head {{ display: flex; align-items: center; gap: .55rem; }}
.fb-note-icon {{ display: inline-grid; place-items: center; width: 2rem; height: 2rem;
  border-radius: 10px; background: var(--fb-primary-soft); color: var(--fb-primary); }}
.fb-note-head:not(.fb-unread) .fb-note-icon {{ background: #eef1f6; color: var(--fb-muted); }}
.fb-dot {{ width: .55rem; height: .55rem; border-radius: 50%; background: var(--fb-primary);
  margin-left: auto; box-shadow: 0 0 0 3px var(--fb-primary-soft); }}
.fb-group {{ font-size: .74rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: var(--fb-muted); margin: .9rem 0 .1rem; }}
[class*="st-key-fbempty-"] {{ background: linear-gradient(180deg, #fff 0%, #f8faff 100%);
  border: 1.5px dashed #cdd8eb; border-radius: 18px; padding: 2.4rem 1.5rem; }}
.fb-empty {{ text-align: center; color: var(--fb-muted); }}
.fb-empty .big {{ width: 62px; height: 62px; margin: 0 auto .85rem auto; border-radius: 18px;
  display: grid; place-items: center; background: var(--fb-primary-soft);
  color: var(--fb-primary); font-size: 1.6rem; }}
.fb-empty h4 {{ margin: 0 0 .3rem 0; padding: 0; color: var(--fb-ink); font-size: 1.1rem; }}
.fb-empty p {{ margin: 0 auto; max-width: 30rem; font-size: .93rem; }}

/* ===== report stepper ===== */
.fb-steps {{ display: flex; gap: .5rem; background: #fff; border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius); padding: .7rem; box-shadow: var(--fb-shadow);
  margin-bottom: 1.2rem; }}
.fb-step {{ flex: 1; display: flex; align-items: center; gap: .6rem; padding: .45rem .7rem;
  border-radius: 10px; color: var(--fb-faint); font-size: .9rem; font-weight: 600; }}
.fb-step b {{ width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center;
  background: #eef1f6; color: var(--fb-faint); font-size: .82rem; flex: none; }}
.fb-step small {{ display: block; font-weight: 500; font-size: .74rem; color: #98a2b3; }}
.fb-step.done b {{ background: var(--fb-success-soft); color: var(--fb-success); }}
.fb-step.done {{ color: var(--fb-success); }}
.fb-step.now {{ background: var(--fb-primary-soft); color: var(--fb-ink); }}
.fb-step.now b {{ background: var(--fb-primary); color: #fff; }}

/* ===== status timeline ===== */
.fb-timeline {{ display: flex; align-items: flex-start; gap: 0; margin: .4rem 0 .2rem 0; }}
.fb-timeline .t {{ flex: 1; position: relative; text-align: center; font-size: .78rem;
  color: var(--fb-faint); font-weight: 600; }}
.fb-timeline .t::before {{ content: ""; position: absolute; top: 11px; left: -50%; width: 100%;
  height: 2px; background: var(--fb-line-2); z-index: 0; }}
.fb-timeline .t:first-child::before {{ display: none; }}
.fb-timeline .dot {{ position: relative; z-index: 1; width: 24px; height: 24px;
  margin: 0 auto .35rem; border-radius: 50%; display: grid; place-items: center;
  background: #eef1f6;
  border: 2px solid var(--fb-line-2); font-size: .7rem; }}
.fb-timeline .t.done {{ color: var(--fb-success); }}
.fb-timeline .t.done .dot {{ background: var(--fb-success); border-color: var(--fb-success);
  color: #fff; }}
.fb-timeline .t.done::before, .fb-timeline .t.now::before {{ background: var(--fb-success); }}
.fb-timeline .t.now {{ color: var(--fb-primary); }}
.fb-timeline .t.now .dot {{ background: #fff; border-color: var(--fb-primary);
  box-shadow: var(--fb-ring); }}
.fb-timeline .t.stop {{ color: var(--fb-danger); }}
.fb-timeline .t.stop .dot {{ background: var(--fb-danger); border-color: var(--fb-danger);
  color: #fff; }}

/* ===== tiles, flows and status ===== */
.fb-tile {{ background: #fff; border: 1px solid var(--fb-line); border-radius: var(--fb-radius);
  padding: 1.2rem 1.25rem; box-shadow: var(--fb-shadow); height: 100%; }}
.fb-tile .ico {{ width: 42px; height: 42px; border-radius: 12px; display: grid;
  place-items: center; background: var(--fb-primary-soft); color: var(--fb-primary);
  font-size: 1.2rem; margin-bottom: .75rem; }}
.fb-tile h4 {{ margin: 0 0 .3rem 0; padding: 0; font-size: 1rem; color: var(--fb-ink);
  font-weight: 700; }}
.fb-tile p {{ margin: 0; color: #4b5870; font-size: .89rem; line-height: 1.5; }}
.fb-flow {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: .9rem; }}
.fb-flow .stage {{ position: relative; background: #fff; border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius); padding: 1.1rem; box-shadow: var(--fb-shadow); }}
.fb-flow .stage:not(:last-child)::after {{ content: "→"; position: absolute; right: -.85rem;
  top: 50%; transform: translateY(-50%); color: #93a7d4; font-weight: 800; z-index: 2; }}
.fb-flow .n {{ font-size: .72rem; font-weight: 800; letter-spacing: .1em;
  color: var(--fb-primary); }}
.fb-flow h4 {{ margin: .35rem 0 .25rem 0; padding: 0; font-size: .98rem; color: var(--fb-ink); }}
.fb-flow p {{ margin: 0; font-size: .85rem; color: #4b5870; line-height: 1.45; }}
.fb-flow .top {{ display: flex; align-items: center; justify-content: space-between;
  margin-bottom: .6rem; }}
.fb-flow .top .n {{ text-transform: uppercase; }}
.fb-flow .top .ico {{ width: 40px; height: 40px; border-radius: 12px; display: grid;
  place-items: center; background: var(--fb-primary-soft); font-size: 1.15rem; }}
.fb-flow .ico {{ font-size: 1.3rem; color: var(--fb-primary); }}
.fb-fact {{ display: flex; align-items: center; gap: .4rem; color: var(--fb-muted);
  font-size: var(--fb-text-xs); font-weight: 700; text-transform: uppercase;
  letter-spacing: .07em; }}

/* ===== photo viewer and detection overlays ===== */
.fb-photo {{ border-radius: var(--fb-radius); overflow: hidden; border: 1px solid var(--fb-line);
  background: #fff; box-shadow: var(--fb-shadow); }}
.fb-photo img {{ width: 100%; max-height: 440px; object-fit: contain; display: block;
  background: #eef2f8; }}
.fb-photo .fb-noimg {{ min-height: 320px; }}
.fb-viewer {{ position: relative; display: block; line-height: 0; }}
.fb-viewer img {{ width: 100%; height: auto; max-height: none; object-fit: fill; }}
.fb-box {{ position: absolute; border: 2px solid var(--fb-detect); border-radius: 6px;
  box-shadow: 0 0 0 1px rgba(255,255,255,.6) inset, 0 4px 12px -4px rgba(15,110,100,.6);
  pointer-events: none; }}
.fb-box span {{ position: absolute; left: -2px; top: -1.45rem; line-height: 1.2;
  white-space: nowrap; background: var(--fb-detect); color: #fff; font-size: .7rem;
  font-weight: 700;
  padding: .12rem .4rem; border-radius: 5px 5px 5px 0; }}
.fb-photo-caption {{ display: flex; align-items: center; gap: .4rem; padding: .6rem .9rem;
  color: var(--fb-muted); font-size: .8rem; border-top: 1px solid var(--fb-line);
  background: #fbfcfe; line-height: 1.4; }}
.fb-title {{ margin: .55rem 0 .2rem 0; padding: 0; font-size: 1.9rem; font-weight: 800;
  color: var(--fb-ink); letter-spacing: -.025em; line-height: 1.2; }}
.fb-preview {{ border-radius: 12px; overflow: hidden; box-shadow: var(--fb-shadow); }}

/* ===== responsive ===== */
@media (max-width: 1024px) {{
  [data-testid="stMainBlockContainer"] {{ padding: 1.2rem 1.4rem 2.5rem; }}
  .fb-stat {{ flex-direction: column; gap: .6rem; }}
  .fb-flow {{ grid-template-columns: 1fr 1fr; }}
  .fb-flow .stage::after {{ display: none; }}
}}
@media (max-width: 768px) {{
  [data-testid="stMainBlockContainer"] {{ padding: 1rem .9rem 2rem; }}
  .fb-hero {{ padding: 1.6rem 1.4rem; }}
  .fb-hero.with-art {{ grid-template-columns: 1fr; padding: 1.9rem 1.4rem; gap: 1.8rem; }}
  .fb-hero h1, .fb-hero.with-art h1 {{ font-size: 1.85rem; }}
  .fb-art {{ margin: 0 auto; }}
  .fb-head {{ gap: .75rem; }}
  .fb-head .chip {{ width: 42px; height: 42px; font-size: 1.15rem; }}
  .fb-head h1 {{ font-size: 1.45rem; }}
  .fb-steps {{ flex-wrap: wrap; }}
  .fb-step {{ flex: 1 1 45%; }}
  .fb-stat {{ min-height: 0; }}
  .fb-stat .value {{ font-size: 1.7rem; }}
  .fb-title {{ font-size: 1.5rem; }}
  .fb-timeline .t {{ font-size: .7rem; }}
}}
@media (max-width: 480px) {{
  .fb-flow {{ grid-template-columns: 1fr; }}
  .fb-media, .fb-media img {{ height: 160px; }}
}}
/* Streamlit stacks columns when the *viewport* is under 640 px. With the sidebar open on
   a tablet (768 to 1000 px) the main area itself is under 640 px, and the columns stayed
   side by side: filters read "Lo" and "All c", and text spilled out of the Privacy panels
   (Chrome, 2026-12-17). Stack them by the main area's own width, as on a phone. */
[data-testid="stMain"] {{ container-type: inline-size; }}
@container (max-width: 640px) {{
  [data-testid="stColumn"] {{ min-width: calc(100% - 1.5rem); }}
}}
/* With the sidebar collapsed (always on phones), Streamlit's expand button sits at the
   top left, 16 to 44 px down: it covered the breadcrumb and was almost invisible on the
   dashboard's dark hero (Chrome, 2026-12-17). Start the page below it. */
.stApp:has([data-testid="stExpandSidebarButton"]) [data-testid="stMainBlockContainer"] {{
  padding-top: 3.6rem; }}
/* ===== polish layer (2026-12-19): one look on every page, after the sign-in page ===== */
/* Page titles and banners ease in when a page opens. */
.fb-head, .fb-hero, .fb-empty {{ animation: fb-rise .32s var(--fb-ease) both; }}
.fb-head h1 {{ letter-spacing: -.025em; }}
.fb-section h3 {{ letter-spacing: -.015em; }}
/* Inputs: the sign-in page's fields, everywhere. */
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {{
  background: #fff; border: 1.5px solid var(--fb-line-2);
  transition: border-color .15s, box-shadow .15s; }}
[data-baseweb="input"]:hover, [data-baseweb="textarea"]:hover,
[data-baseweb="select"] > div:hover {{ border-color: #b8c3d6; }}
[data-baseweb="input"] input, [data-baseweb="textarea"] textarea {{ font-size: var(--fb-text-md); }}
[data-baseweb="input"] input::placeholder,
[data-baseweb="textarea"] textarea::placeholder {{ color: var(--fb-faint); }}
[data-testid="stWidgetLabel"] {{ margin-bottom: .15rem; }}
/* Choices drawn as pills ("I lost something" / "I found something", filters). */
[data-testid="stRadio"] [role="radiogroup"] {{ gap: .5rem; flex-wrap: wrap; }}
[data-testid="stRadio"] [role="radiogroup"] > label {{ margin: 0; padding: .5rem .95rem;
  border: 1.5px solid var(--fb-line-2); border-radius: var(--fb-pill); background: #fff;
  font-weight: 600; transition: border-color .15s, background .15s, box-shadow .15s; }}
[data-testid="stRadio"] [role="radiogroup"] > label:hover {{ border-color: var(--fb-primary); }}
[data-testid="stRadio"] [role="radiogroup"] > label:has(input:checked) {{
  border-color: var(--fb-primary); background: var(--fb-primary-soft);
  box-shadow: 0 0 0 1px var(--fb-primary) inset; }}
[data-testid="stRadio"] [role="radiogroup"] > label:has(input:checked) p {{
  color: var(--fb-primary-dark); }}
/* Photo upload: a large, friendly drop zone. */
[data-testid="stFileUploaderDropzone"] {{ border-radius: var(--fb-radius); padding: 1.5rem 1.25rem;
  background: linear-gradient(180deg, #fbfcff 0%, #f3f6fe 100%); }}
[data-testid="stFileUploaderDropzoneInstructions"] svg {{ color: var(--fb-primary); }}
[data-testid="stFileUploaderDropzone"] button {{ border-radius: var(--fb-radius-sm); }}
[data-testid="stFileUploaderFile"] {{ background: #fff; border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius-sm); padding: .4rem .6rem; }}
[data-testid="stImage"] img {{ border-radius: var(--fb-radius-sm); }}
/* Alerts: a coloured edge, so success, warning and error read at a glance. */
[data-testid="stAlertContainer"] {{ border: 1px solid transparent; box-shadow: var(--fb-shadow-sm);
  border-left-width: 4px; }}
[data-testid="stAlertContentSuccess"] {{ font-weight: 500; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {{
  border-color: #bfe5d3; border-left-color: {SUCCESS}; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {{
  border-color: #f5c2cc; border-left-color: {DANGER}; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{
  border-color: #f3d9a8; border-left-color: {WARNING}; }}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {{
  border-color: #cfdaf8; border-left-color: {PRIMARY}; }}
[data-testid="stToast"] {{ border-radius: 14px; box-shadow: var(--fb-shadow-lg); }}
/* Buttons: one height, a clear submit. */
[data-testid^="stBaseButton"], [data-testid^="stBaseLinkButton"], a.fb-authlink {{
  min-height: 2.6rem; border-radius: var(--fb-radius-sm); }}
[data-testid="stFormSubmitButton"] [data-testid="stBaseButton-primaryFormSubmit"] {{
  min-height: 2.9rem; padding-left: 1.4rem; padding-right: 1.4rem; font-size: 1rem; }}
[data-testid="stSpinner"] {{ color: var(--fb-primary); font-weight: 600; }}
[data-testid="stExpander"] details {{ background: #fff; box-shadow: var(--fb-shadow-sm); }}
[data-testid="stExpander"] summary:hover p {{ color: var(--fb-primary); }}
/* Item cards: the photo zooms slightly on hover; titles stay on two lines. */
[class*="st-key-fbcard"] .fb-media img {{ transition: transform .35s var(--fb-ease); }}
[class*="st-key-fbcard"]:hover .fb-media img {{ transform: scale(1.03); }}
.fb-card h4 {{ display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; }}
/* Item page: a framed photo. */
.fb-photo {{ border-radius: var(--fb-radius); overflow: hidden; box-shadow: var(--fb-shadow); }}
/* Small screens: statistics two by two, filters in pairs, instead of one long column. */
@container (max-width: 640px) {{
  [class*="st-key-fbstats"] [data-testid="stColumn"] {{ min-width: calc(50% - 1rem);
    flex: 1 1 calc(50% - 1rem); }}
  [class*="st-key-fbstats"] .fb-stat {{ padding: .9rem 1rem; gap: .4rem; border-radius: 14px; }}
  [class*="st-key-fbstats"] .fb-stat .ico {{ width: 34px; height: 34px; font-size: 1rem; }}
  .st-key-fbpanel-filters [data-testid="stColumn"]:not(:first-child):not(:last-child) {{
    min-width: calc(50% - 1rem); flex: 1 1 calc(50% - 1rem); }}
  .fb-features .row {{ flex-wrap: wrap; }}
  .fb-features .txt {{ flex: 1 1 70%; }}
  .fb-features .fb-pill {{ margin-left: 3.4rem; }}
}}
/* ===== refinement layer (2026-12-19, round 2): calmer, more premium ===== */
/* Page: a soft blue glow at the top, more breathing room, crisper text. */
[data-testid="stAppViewContainer"] {{ background:
  radial-gradient(900px 320px at 100% -80px, rgba(47,91,234,.10), transparent 70%),
  radial-gradient(700px 260px at 0% -60px, rgba(122,162,255,.08), transparent 70%),
  var(--fb-bg); }}
.stApp {{ -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility; }}
[data-testid="stMainBlockContainer"] {{ max-width: 1240px; padding-top: 2rem; }}
/* Sidebar: pill-shaped links, a bright active item, quieter group labels. */
[data-testid="stSidebar"] {{ border-right: 1px solid rgba(255,255,255,.06);
  box-shadow: 8px 0 30px -20px rgba(12,26,58,.6); }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {{ padding: .55rem .8rem;
  margin: 2px 0; border-radius: 12px; }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {{
  background: rgba(255,255,255,.08); transform: translateX(2px); }}
[data-testid="stSidebar"] .st-key-fb-nav-current [data-testid="stPageLink-NavLink"] {{
  background: linear-gradient(90deg, rgba(122,162,255,.28), rgba(122,162,255,.08));
  box-shadow: inset 3px 0 0 #a9c2ff, 0 6px 16px -10px rgba(0,0,0,.5); }}
[data-testid="stSidebar"] .st-key-fb-nav-current [data-testid="stPageLink-NavLink"] p {{
  font-weight: 700; }}
.fb-side-label {{ color: #6c7fa3; letter-spacing: .16em; margin-top: 1.1rem; }}
.fb-brand {{ padding-bottom: 1.4rem; }}
.fb-brand .name {{ font-size: 1.28rem; }}
.fb-avatar {{ box-shadow: 0 0 0 2px rgba(169,194,255,.35); }}
/* Page titles: a larger title with a gradient icon tile. */
.fb-head {{ margin-bottom: 1.8rem; }}
.fb-head .chip {{
  background: linear-gradient(135deg, #7aa2ff 0%, {PRIMARY} 60%, {PRIMARY_DARK} 100%);
  color: #fff; box-shadow: 0 10px 22px -12px rgba(47,91,234,.9); border: none; }}
.fb-head h1 {{ font-size: 2rem; letter-spacing: -.03em; }}
.fb-head p {{ font-size: 1rem; }}
.fb-section {{ margin-top: 2rem; padding-bottom: .6rem; border-bottom: 1px solid var(--fb-line); }}
.fb-section h3 {{ font-size: 1.25rem; font-weight: 800; }}
/* Surfaces: softer borders, a gentle lift on hover. */
[class*="st-key-fbpanel"] {{ border-color: #e6ebf3; border-radius: 18px; padding: 1.5rem 1.6rem;
  box-shadow: 0 1px 2px rgba(12,26,58,.04), 0 12px 32px -20px rgba(12,26,58,.22); }}
[class*="st-key-fbcard"] {{ border-color: #e6ebf3; border-radius: 18px; }}
[class*="st-key-fbcard"]:hover {{ border-color: #c9d5f5;
  box-shadow: 0 2px 6px rgba(12,26,58,.05), 0 22px 40px -20px rgba(47,91,234,.35); }}
.fb-stat {{ border-radius: 18px; border-color: #e6ebf3;
  transition: transform .18s var(--fb-ease), box-shadow .18s var(--fb-ease); }}
.fb-stat:hover {{ transform: translateY(-2px); box-shadow: var(--fb-shadow-lg); }}
.fb-stat .value {{ letter-spacing: -.03em; }}
/* Footer: centred and quiet. */
.fb-footer {{ justify-content: center; gap: 1.5rem; flex-wrap: wrap; text-align: center;
  opacity: .9; }}
@media (prefers-reduced-motion: reduce) {{
  [data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover,
  .fb-stat:hover {{ transform: none; }}
}}
@media (prefers-reduced-motion: reduce) {{
  * {{ transition: none !important; animation: none !important; }}
  [class*="st-key-fbcard"]:hover .fb-media img {{ transform: none; }}
  [class*="st-key-fbcard"]:hover {{ transform: none; }}
}}
</style>
"""


def apply_theme() -> None:
    st.html(_CSS)
