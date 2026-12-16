"""FindBack's look: deep navy, white surfaces and light-blue accents.

Plain CSS only (no JavaScript). Colours, fonts and radii that Streamlit can set itself
live in ``.streamlit/config.toml``; this sheet styles FindBack's own HTML blocks and
gives Streamlit's widgets a calmer, more consistent finish.
"""

from typing import Final

import streamlit as st

from findback_frontend.ui.icons import ICON_CSS

NAVY: Final = "#0b2545"
NAVY_2: Final = "#13315c"
BLUE: Final = "#1d4ed8"
SKY: Final = "#e8f0fe"

_CSS: Final = f"""
<style>
:root {{
  --fb-navy: {NAVY}; --fb-navy-2: {NAVY_2}; --fb-blue: {BLUE}; --fb-sky: {SKY};
  --fb-ink: #0f1b2d; --fb-muted: #5b6b82; --fb-line: #e3e9f2; --fb-bg: #f5f7fb;
  --fb-radius: 16px;
  --fb-shadow: 0 1px 2px rgba(11,37,69,.04), 0 4px 14px -6px rgba(11,37,69,.10);
  --fb-shadow-lg: 0 2px 4px rgba(11,37,69,.05), 0 16px 32px -14px rgba(11,37,69,.28);
}}

/* ---------- page frame ---------- */
[data-testid="stMainBlockContainer"] {{ max-width: 1240px; padding-top: 2.2rem;
  padding-bottom: 4rem; }}
header[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stText"] {{ font-family: inherit; white-space: pre-wrap; color: var(--fb-ink);
  font-size: .95rem; line-height: 1.55; }}
[data-testid="stWidgetLabel"] p {{ font-weight: 600; color: #1e293b; }}
[data-testid="stCaptionContainer"] {{ color: var(--fb-muted); }}
[data-testid="stAlertContainer"] {{ border-radius: 12px; }}
.fb-i {{ display: inline-block; width: 1em; height: 1em; flex: none; vertical-align: -0.15em;
  background-color: currentColor; -webkit-mask: no-repeat center / contain;
  mask: no-repeat center / contain; }}
{ICON_CSS}

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] {{
  background: radial-gradient(120% 60% at 0% 0%, #1b3f73 0%, transparent 60%),
              linear-gradient(180deg, {NAVY} 0%, #0e2b50 55%, {NAVY_2} 100%);
}}
[data-testid="stSidebarUserContent"] {{ padding-top: .4rem; }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {{
  border-radius: 10px; padding: .5rem .75rem; margin: 1px 0; transition: background .15s;
}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {{
  background: rgba(255,255,255,.08);
}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p,
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] span {{
  color: #c9d7ea; font-weight: 500; }}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover p,
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover span {{ color: #fff; }}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {{ color: #9fb3cf; }}
[data-testid="stSidebar"] [data-testid="stText"] {{ color: #fff; font-weight: 600; }}
.fb-brand {{ display: flex; align-items: center; gap: .75rem; padding: .2rem 0 1.2rem 0; }}
.fb-logo {{
  width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center;
  background: linear-gradient(135deg, #60a5fa 0%, {BLUE} 100%); color: #fff;
  font-size: 1.25rem; box-shadow: 0 6px 18px -6px rgba(96,165,250,.7);
}}
.fb-brand .name {{ color: #fff; font-weight: 800; font-size: 1.25rem; letter-spacing: -.01em;
  line-height: 1.1; }}
.fb-brand .tag {{ color: #9fb3cf; font-size: .78rem; }}
.fb-side-label {{ color: #7f97b8; font-size: .7rem; font-weight: 700; letter-spacing: .12em;
  text-transform: uppercase; margin: .4rem 0 .35rem .75rem; }}
.fb-side-rule {{ border-top: 1px solid rgba(255,255,255,.10); margin: 1rem 0 .8rem 0; }}
.fb-avatar {{
  width: 38px; height: 38px; border-radius: 50%; display: grid; place-items: center;
  background: linear-gradient(135deg, #60a5fa, {BLUE}); color: #fff; font-weight: 700;
}}

/* ---------- buttons ---------- */
[data-testid="stBaseButton-primary"], [data-testid="stBaseLinkButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"] {{
  background: linear-gradient(135deg, #2563eb 0%, {BLUE} 55%, #1e40af 100%);
  border: none; font-weight: 600; color: #fff;
  box-shadow: 0 8px 18px -8px rgba(29,78,216,.65); transition: transform .12s, box-shadow .12s;
}}
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseLinkButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover {{
  transform: translateY(-1px); box-shadow: 0 12px 22px -10px rgba(29,78,216,.75); color: #fff;
}}
[data-testid="stBaseButton-primary"]:disabled {{ background: #b8c7e0; box-shadow: none;
  color: #fff; transform: none; }}
[data-testid="stBaseButton-secondary"], [data-testid="stBaseLinkButton-secondary"] {{
  background: #fff; font-weight: 600; color: var(--fb-navy);
}}
[data-testid="stBaseButton-secondary"]:hover {{ border-color: var(--fb-blue);
  color: var(--fb-blue); background: #f8fbff; }}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"],
[data-testid="stSidebar"] [data-testid="stBaseLinkButton-secondary"] {{
  background: rgba(255,255,255,.06); color: #fff; border-color: rgba(255,255,255,.18);
}}

/* ---------- inputs ---------- */
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within,
[data-baseweb="select"] > div:focus-within {{
  box-shadow: 0 0 0 3px rgba(29,78,216,.14); border-color: var(--fb-blue);
}}
.st-key-fb-search [data-baseweb="input"] {{ border-radius: 14px; border: 1.5px solid #c9d7ea;
  box-shadow: var(--fb-shadow); }}
.st-key-fb-search input {{ font-size: 1.05rem; }}
.st-key-fb-search [data-baseweb="base-input"] {{ padding-top: .45rem; padding-bottom: .45rem; }}
.st-key-fb-search [data-testid="stTextInputIcon"] {{ color: var(--fb-blue); font-size: 1.3rem; }}
[data-testid="stFileUploaderDropzone"] {{ border: 1.5px dashed #b9cbe6; background: #f8fbff;
  border-radius: 14px; }}

/* ---------- surfaces (keyed Streamlit containers) ---------- */
[class*="st-key-fbpanel"] {{
  background: #fff; border: 1px solid var(--fb-line); border-radius: var(--fb-radius);
  padding: 1.3rem 1.4rem; box-shadow: var(--fb-shadow);
}}
[class*="st-key-fbcard"] {{
  background: #fff; border: 1px solid var(--fb-line); border-radius: var(--fb-radius);
  padding: 0 0 1rem 0; box-shadow: var(--fb-shadow); overflow: hidden; height: 100%;
  transition: transform .16s ease, box-shadow .16s ease, border-color .16s;
}}
[class*="st-key-fbcard"]:hover {{ transform: translateY(-3px); box-shadow: var(--fb-shadow-lg);
  border-color: #cddbf1; }}
[class*="st-key-fbcard"] [data-testid="stButton"] {{ padding: 0 1rem; }}
[class*="st-key-fbmatch"] {{
  background: #fff; border: 1px solid var(--fb-line); border-left: 4px solid var(--fb-blue);
  border-radius: 12px; padding: 1rem 1.2rem;
}}
[class*="st-key-fbfacts"] [data-testid="stText"] {{ font-weight: 600; font-size: 1rem; }}
[data-testid="stForm"] {{ border: none; padding: 0; }}

/* ---------- hero and page header ---------- */
.fb-hero {{
  position: relative; overflow: hidden; color: #fff; border-radius: 22px;
  padding: 2.2rem 2.4rem; min-height: 100%;
  background: radial-gradient(90% 120% at 100% 0%, rgba(96,165,250,.45) 0%, transparent 55%),
              linear-gradient(125deg, {NAVY} 0%, #12396b 55%, #1e4f96 100%);
  box-shadow: var(--fb-shadow-lg);
}}
.fb-hero::after {{
  content: ""; position: absolute; right: -60px; bottom: -80px; width: 260px; height: 260px;
  border-radius: 50%; border: 36px solid rgba(255,255,255,.06);
}}
.fb-eyebrow {{ display: inline-flex; align-items: center; gap: .4rem; font-size: .75rem;
  font-weight: 700; letter-spacing: .12em; text-transform: uppercase; color: #9cc3ff; }}
.fb-hero h1 {{ color: #fff; font-size: 2.1rem; line-height: 1.15; margin: .5rem 0 .6rem 0;
  font-weight: 800; letter-spacing: -.02em; padding: 0; }}
.fb-hero p {{ color: #d6e4f7; font-size: 1.02rem; margin: 0; max-width: 40rem; }}
.fb-howto {{ display: flex; gap: .8rem; margin-top: 1.6rem; flex-wrap: wrap; position: relative;
  z-index: 1; }}
.fb-howto div {{ display: flex; align-items: center; gap: .55rem; background: rgba(255,255,255,.08);
  border: 1px solid rgba(255,255,255,.14); border-radius: 999px; padding: .4rem .9rem .4rem .45rem;
  color: #eaf2ff; font-size: .86rem; font-weight: 500; }}
.fb-howto b {{ width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center;
  background: #fff; color: {NAVY}; font-size: .78rem; }}
.fb-head {{ display: flex; align-items: center; gap: 1rem; margin: 0 0 1.4rem 0; }}
.fb-head .chip {{
  width: 52px; height: 52px; border-radius: 14px; display: grid; place-items: center; flex: none;
  background: linear-gradient(135deg, {NAVY} 0%, #1e4f96 100%); color: #fff; font-size: 1.45rem;
  box-shadow: 0 10px 22px -12px rgba(11,37,69,.8);
}}
.fb-head h1 {{ font-size: 1.85rem; font-weight: 800; color: var(--fb-navy); margin: 0;
  padding: 0; letter-spacing: -.02em; line-height: 1.2; }}
.fb-head p {{ margin: .15rem 0 0 0; color: var(--fb-muted); font-size: .98rem; }}

/* ---------- statistics ---------- */
.fb-stat {{
  background: #fff; border: 1px solid var(--fb-line); border-radius: var(--fb-radius);
  padding: 1.15rem 1.25rem; box-shadow: var(--fb-shadow); display: flex; gap: 1rem;
  align-items: flex-start; min-height: 140px;
}}
.fb-stat .ico {{ width: 46px; height: 46px; border-radius: 12px; display: grid;
  place-items: center; font-size: 1.3rem; flex: none; }}
.fb-stat .label {{ color: var(--fb-muted); font-size: .74rem; font-weight: 700;
  text-transform: uppercase; letter-spacing: .04em; line-height: 1.3; }}
.fb-stat .value {{ color: var(--fb-navy); font-size: 2.1rem; font-weight: 800; line-height: 1.1;
  margin: .15rem 0; letter-spacing: -.02em; }}
.fb-stat .hint {{ color: #7a889c; font-size: .82rem; }}
.tone-red .ico {{ background: #fdecec; color: #c0392b; }}
.tone-green .ico {{ background: #e5f6ec; color: #17803d; }}
.tone-blue .ico {{ background: {SKY}; color: {BLUE}; }}
.tone-navy .ico {{ background: #e6ebf3; color: {NAVY}; }}

/* ---------- section titles ---------- */
.fb-section {{ display: flex; align-items: flex-end; justify-content: space-between;
  margin: 2rem 0 .9rem 0; }}
.fb-section h3 {{ margin: 0; padding: 0; font-size: 1.3rem; font-weight: 750;
  color: var(--fb-navy); }}
.fb-section p {{ margin: .15rem 0 0 0; color: var(--fb-muted); font-size: .92rem; }}
.fb-sub {{ display: flex; align-items: center; gap: .7rem; margin: 0 0 .9rem 0; }}
.fb-sub .num {{ width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center;
  background: {SKY}; color: {BLUE}; font-weight: 800; font-size: .9rem; flex: none; }}
.fb-sub h4 {{ margin: 0; padding: 0; font-size: 1.08rem; font-weight: 700; color: var(--fb-navy); }}
.fb-sub p {{ margin: 0; color: var(--fb-muted); font-size: .86rem; }}

/* ---------- item cards ---------- */
.fb-card {{ display: flex; flex-direction: column; }}
.fb-media {{ position: relative; height: 180px; background: #eef3fa; }}
.fb-media img {{ width: 100%; height: 180px; object-fit: cover; display: block; }}
.fb-media .over {{ position: absolute; top: .7rem; left: .7rem; right: .7rem; display: flex;
  flex-wrap: wrap; gap: .3rem; }}
.fb-noimg {{
  width: 100%; height: 100%; min-height: 180px; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: .45rem;
  background: radial-gradient(80% 80% at 50% 30%, #f4f8fe 0%, #e3ecf8 100%);
  color: #7a8ca6; font-size: .78rem; font-weight: 600; letter-spacing: .04em;
}}
.fb-noimg span {{ width: 64px; height: 64px; border-radius: 50%; display: grid;
  place-items: center; background: #fff; font-size: 1.9rem; box-shadow: var(--fb-shadow); }}
.fb-body {{ padding: .95rem 1.1rem .3rem 1.1rem; }}
.fb-cat {{ color: {BLUE}; font-size: .75rem; font-weight: 700; letter-spacing: .06em;
  text-transform: uppercase; }}
.fb-body h4 {{ margin: .25rem 0 .35rem 0; padding: 0; color: var(--fb-navy); font-size: 1.07rem;
  font-weight: 700; line-height: 1.3; display: -webkit-box; -webkit-line-clamp: 2;
  -webkit-box-orient: vertical; overflow: hidden; }}
.fb-desc {{ color: #435369; font-size: .89rem; line-height: 1.45; min-height: 2.6em;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
.fb-meta {{ display: flex; align-items: center; gap: .4rem; color: var(--fb-muted);
  font-size: .83rem; margin-top: .4rem; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }}
.fb-meta .fb-i {{ color: #8aa0bd; }}
.fb-list div {{ display: flex; gap: .55rem; align-items: flex-start; color: #435369;
  font-size: .87rem; line-height: 1.45; margin: .55rem 0; }}
.fb-list .fb-i {{ color: var(--fb-blue); margin-top: .2rem; }}

/* ---------- badges ---------- */
.fb-badge {{ display: inline-flex; align-items: center; gap: .35rem; padding: .22rem .65rem;
  border-radius: 999px; font-size: .74rem; font-weight: 700; letter-spacing: .02em;
  background: #fff; box-shadow: 0 1px 2px rgba(11,37,69,.12); }}
.fb-badge::before {{ content: ""; width: 7px; height: 7px; border-radius: 50%;
  background: currentColor; }}
.fb-lost {{ background: #fdecec; color: #b42318; }}
.fb-found {{ background: #e3f6ea; color: #136c34; }}
.fb-open {{ background: {SKY}; color: {BLUE}; }}
.fb-returned {{ background: #eef1f5; color: #475569; }}
.fb-demo {{ background: #fff4d6; color: #8a5a00; }}

/* ---------- notes and empty states ---------- */
.fb-note {{ display: flex; gap: .7rem; align-items: flex-start; background: #f3f7fd;
  border: 1px solid #dce7f7; border-radius: 12px; padding: .85rem 1rem; color: #23344d;
  font-size: .93rem; }}
.fb-note .fb-i {{ color: {BLUE}; margin-top: .15rem; }}
.fb-empty {{ text-align: center; background: #fff; border: 1.5px dashed #cfdcee;
  border-radius: var(--fb-radius); padding: 2.4rem 1.5rem; color: var(--fb-muted); }}
.fb-empty .big {{ width: 64px; height: 64px; margin: 0 auto .8rem auto; border-radius: 18px;
  display: grid; place-items: center; background: {SKY}; color: {BLUE}; font-size: 1.7rem; }}
.fb-empty h4 {{ margin: 0 0 .3rem 0; padding: 0; color: var(--fb-navy); font-size: 1.1rem; }}
.fb-empty p {{ margin: 0 auto; max-width: 30rem; font-size: .93rem; }}

/* ---------- report stepper ---------- */
.fb-steps {{ display: flex; gap: .5rem; background: #fff; border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius); padding: .8rem; box-shadow: var(--fb-shadow);
  margin-bottom: 1.2rem; }}
.fb-step {{ flex: 1; display: flex; align-items: center; gap: .6rem; padding: .45rem .7rem;
  border-radius: 10px; color: #7a889c; font-size: .9rem; font-weight: 600; }}
.fb-step b {{ width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center;
  background: #eef1f5; color: #7a889c; font-size: .82rem; flex: none; }}
.fb-step small {{ display: block; font-weight: 500; font-size: .74rem; color: #94a3b8; }}
.fb-step.done b {{ background: #e3f6ea; color: #136c34; }}
.fb-step.done {{ color: #136c34; }}
.fb-step.now {{ background: {SKY}; color: var(--fb-navy); }}
.fb-step.now b {{ background: {BLUE}; color: #fff; }}

/* ---------- feature tiles, flows and status ---------- */
.fb-tile {{ background: #fff; border: 1px solid var(--fb-line); border-radius: var(--fb-radius);
  padding: 1.2rem 1.25rem; box-shadow: var(--fb-shadow); height: 100%; }}
.fb-tile .ico {{ width: 42px; height: 42px; border-radius: 12px; display: grid;
  place-items: center; background: {SKY}; color: {BLUE}; font-size: 1.2rem;
  margin-bottom: .75rem; }}
.fb-tile h4 {{ margin: 0 0 .3rem 0; padding: 0; font-size: 1rem; color: var(--fb-navy);
  font-weight: 700; }}
.fb-tile p {{ margin: 0; color: #4a5a70; font-size: .89rem; line-height: 1.5; }}
.fb-flow {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: .9rem; }}
.fb-flow .stage {{ position: relative; background: #fff; border: 1px solid var(--fb-line);
  border-radius: var(--fb-radius); padding: 1.1rem; box-shadow: var(--fb-shadow); }}
.fb-flow .stage:not(:last-child)::after {{ content: "→"; position: absolute; right: -.85rem;
  top: 50%; transform: translateY(-50%); color: #93acd0; font-weight: 800; z-index: 2; }}
.fb-flow .n {{ font-size: .72rem; font-weight: 800; letter-spacing: .1em; color: {BLUE}; }}
.fb-flow h4 {{ margin: .35rem 0 .25rem 0; padding: 0; font-size: .98rem; color: var(--fb-navy); }}
.fb-flow p {{ margin: 0; font-size: .85rem; color: #4a5a70; line-height: 1.45; }}
.fb-flow .ico {{ font-size: 1.3rem; color: {BLUE}; }}
.fb-status {{ display: flex; gap: 1.1rem; align-items: flex-start; border-radius: var(--fb-radius);
  padding: 1.3rem 1.4rem; background: linear-gradient(135deg, #fffaf0 0%, #fff 70%);
  border: 1px solid #f3dfb4; box-shadow: var(--fb-shadow); }}
.fb-status .ico {{ width: 48px; height: 48px; border-radius: 14px; display: grid; flex: none;
  place-items: center; background: #fff1d6; color: #9a6200; font-size: 1.4rem; }}
.fb-status h4 {{ margin: 0 0 .25rem 0; padding: 0; color: var(--fb-navy); font-size: 1.08rem; }}
.fb-status p {{ margin: 0; color: #4a5a70; font-size: .92rem; line-height: 1.5; }}
.fb-pill {{ display: inline-block; margin-top: .6rem; padding: .2rem .6rem; border-radius: 999px;
  background: #fff1d6; color: #8a5a00; font-size: .74rem; font-weight: 700; }}
.fb-fact {{ display: flex; align-items: center; gap: .4rem; color: var(--fb-muted);
  font-size: .76rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; }}
.fb-photo {{ border-radius: var(--fb-radius); overflow: hidden; border: 1px solid var(--fb-line);
  background: #fff; box-shadow: var(--fb-shadow); }}
.fb-photo img {{ width: 100%; max-height: 420px; object-fit: contain; display: block;
  background: #f1f5fb; }}
.fb-photo .fb-noimg {{ min-height: 320px; }}
.fb-title {{ margin: .55rem 0 .2rem 0; padding: 0; font-size: 1.9rem; font-weight: 800;
  color: var(--fb-navy); letter-spacing: -.02em; line-height: 1.2; }}
@media (max-width: 900px) {{
  .fb-flow {{ grid-template-columns: 1fr 1fr; }}
  .fb-steps {{ flex-wrap: wrap; }}
}}
</style>
"""


def apply_theme() -> None:
    st.html(_CSS)
