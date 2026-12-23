"""Two interactive photo tools for the report page, built on ``st.components.v2``.

* :func:`object_picker`: the photo with numbered boxes around the objects local detection
  found, and one card per object. A click on a box or card selects it. If the item was not
  found, the user draws a box around it.
* :func:`blur_editor`: draw, move, resize and delete blur areas on the photo with a mouse,
  a pen, a finger or the keyboard. Blurred areas look blurred while editing. The server's
  suggestions start switched off: the user accepts each one, or all of them. Undo, redo,
  clear, reset and a clean preview.

Both run in the user's own browser on the photo they are uploading. Nothing is stored or
sent anywhere by these tools: the photo stays in the page, and only numbers (a choice, or
rectangles in the server's pixel grid) come back to Python. The server still blurs the
published thumbnail itself (``/photos/redact``).

The JavaScript below is constant, trusted code. Data from Python (labels from the
detector's fixed vocabulary, numbers, a ``data:`` URL of the user's own photo) is only ever
written with ``textContent`` or as numbers, never as HTML.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, TypedDict

import streamlit as st

from findback_contracts.detections import DetectedObject, DetectionBox
from findback_contracts.photos import Region, SuggestedRegion

NOT_LISTED: Final = -1  # "my item is not one of these": use the whole photo
DRAWN: Final = -2  # a box the user drew around the item
MIN_DRAWN_SIDE: Final = 0.02  # of the photo: a smaller box is a stray tap

_CSS: Final = """
:host { --p:#2f5bea; --pd:#2347c4; --soft:#eef2ff; --ink:#0b1220; --muted:#5b6678;
  --line:#e3e8f0; --amber:#f59e0b; --amberd:#b45309; --teal:#14b8a6; }
.fbt { font-family: "Segoe UI", Inter, system-ui, -apple-system, Roboto, Arial, sans-serif;
  color: var(--ink); }
.stage { position: relative; width: 100%; max-width: 620px; border-radius: 14px;
  overflow: hidden; background: #0f172a; box-shadow: 0 1px 2px rgba(12,26,58,.05),
  0 10px 24px -12px rgba(12,26,58,.35); user-select: none; -webkit-user-select: none; }
.stage img { display: block; width: 100%; height: 100%; object-fit: fill;
  pointer-events: none; }
.box { position: absolute; border: 2px solid var(--p); border-radius: 6px; cursor: pointer;
  background: rgba(47,91,234,.06); transition: border-color .15s, background .15s,
  box-shadow .15s; padding: 0; }
.box .n { position: absolute; left: -2px; top: -2px; min-width: 22px; height: 22px;
  border-radius: 6px 0 8px 0; background: var(--p); color: #fff; font: 700 12px/22px
  system-ui, sans-serif; text-align: center; padding: 0 5px; }
.box:hover { background: rgba(47,91,234,.14); }
.box.dim { border-style: dashed; border-color: rgba(47,91,234,.6); background: transparent; }
.box.sel { border: 3px solid var(--amber); background: rgba(245,158,11,.10);
  box-shadow: 0 0 0 9999px rgba(15,23,42,.35); z-index: 2; }
.box.sel .n { background: var(--amber); color: #1f1300; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(170px, 46%), 1fr));
  gap: .5rem; margin-top: .75rem; max-width: 620px; }
.card { display: flex; align-items: center; gap: .55rem; text-align: left; cursor: pointer;
  border: 1.5px solid #d3dbe7; border-radius: 12px; background: #fff; padding: .55rem .7rem;
  font: inherit; color: var(--ink); transition: border-color .15s, background .15s,
  box-shadow .15s; }
.card:hover { border-color: var(--p); }
.card .n { flex: none; width: 26px; height: 26px; border-radius: 8px; background: var(--soft);
  color: var(--pd); font-weight: 800; display: grid; place-items: center; font-size: 13px; }
.card .t { font-weight: 650; font-size: 14px; line-height: 1.2; }
.card .c { color: var(--muted); font-size: 12px; }
.card.sel { border-color: var(--amber); background: #fffbeb;
  box-shadow: 0 0 0 1px var(--amber) inset; }
.card.sel .n { background: var(--amber); color: #1f1300; }
.card.none .n { background: #f1f5f9; color: var(--muted); }
@media (max-width: 520px) { .card { padding: .45rem .5rem; gap: .4rem; min-width: 0; }
  .card .t { font-size: 13px; overflow-wrap: anywhere; } .card .c { font-size: 11px; } }
.hint { color: var(--muted); font-size: 13px; margin: .55rem 0 0; }
.pick.drawing .stage { cursor: crosshair; touch-action: none; }
.pick.drawing .box { pointer-events: none; opacity: .45; }
.pick.drawing .stage::after { content: "Drag a box around your item"; position: absolute;
  left: 50%; bottom: 12px; transform: translateX(-50%); padding: .35rem .8rem; color: #fff;
  background: rgba(15,23,42,.78); border-radius: 999px; font-size: 13px; font-weight: 600;
  pointer-events: none; white-space: nowrap; z-index: 5; }
.pick.drawing.busy .stage::after { display: none; }
.card:focus-visible, .box:focus-visible, .bar button:focus-visible, .stage:focus-visible {
  outline: 3px solid rgba(47,91,234,.55); outline-offset: 2px; }
/* blur editor */
.ed .stage { cursor: crosshair; touch-action: none; }
.r { position: absolute; border-radius: 4px; touch-action: none; }
.r.manual { border: 2px solid #fff; outline: 1px solid rgba(15,23,42,.5);
  background: rgba(47,91,234,.10); cursor: move; }
.r.on { backdrop-filter: blur(11px); -webkit-backdrop-filter: blur(11px); }
.r.suggested { border: 2px dashed var(--amber); background: rgba(245,158,11,.12);
  cursor: move; }
.r.off { background: transparent; border-color: rgba(245,158,11,.75); opacity: .75; }
.r.off::after { content: "not blurred"; position: absolute; right: 2px; bottom: 2px;
  font: 600 10px/1.2 system-ui, sans-serif; color: #fff; background: rgba(15,23,42,.7);
  padding: 1px 4px; border-radius: 4px; }
.r .tag { position: absolute; left: -2px; top: -2px; font: 700 10px/1.4 system-ui,
  sans-serif; padding: 1px 5px; border-radius: 4px 0 6px 0; color: #fff;
  background: var(--p); pointer-events: none; white-space: nowrap; }
.r.suggested .tag { background: var(--amberd); }
.r.active { box-shadow: 0 0 0 2px #fff, 0 0 0 4px var(--p); z-index: 3; }
.ed.preview .r.on { background: transparent; border-color: transparent; outline: none; }
.ed.preview .r.off { display: none; }
.ed.preview .r .tag, .ed.preview .h { display: none; }
.h { position: absolute; width: 14px; height: 14px; background: #fff; border: 2px solid var(--p);
  border-radius: 50%; touch-action: none; z-index: 4; }
.h::after { content: ""; position: absolute; inset: -9px; }
@media (pointer: coarse) { .h { width: 22px; height: 22px; } }
.h.nw { left: -8px; top: -8px; cursor: nwse-resize; }
.h.ne { right: -8px; top: -8px; cursor: nesw-resize; }
.h.sw { left: -8px; bottom: -8px; cursor: nesw-resize; }
.h.se { right: -8px; bottom: -8px; cursor: nwse-resize; }
.draft { position: absolute; border: 2px dashed #fff; background: rgba(47,91,234,.25);
  pointer-events: none; }
.bar { display: flex; flex-wrap: wrap; gap: .4rem; margin: .6rem 0 .2rem; max-width: 620px; }
.bar button { font: inherit; font-size: 13px; font-weight: 600; color: #1e293b; cursor: pointer;
  background: #fff; border: 1.5px solid #d3dbe7; border-radius: 10px; padding: .38rem .7rem;
  transition: border-color .15s, color .15s; }
.bar button:hover:not(:disabled) { border-color: var(--p); color: var(--p); }
.bar button:disabled { opacity: .45; cursor: default; }
.bar button.on { background: var(--soft); border-color: var(--p); color: var(--pd); }
.bar button.warn { color: #9a1c33; }
.bar button.go { background: var(--p); border-color: var(--p); color: #fff; }
.status { min-height: 1.3em; margin: .55rem 0 0; font-size: 13px; font-weight: 600; }
.status.todo { color: var(--amberd); }
.legend { display: flex; flex-wrap: wrap; gap: .9rem; color: var(--muted); font-size: 12px;
  margin-top: .35rem; }
.legend i { display: inline-block; width: 12px; height: 12px; border-radius: 3px;
  vertical-align: -2px; margin-right: .3rem; }
.legend .m { background: rgba(47,91,234,.45); border: 2px solid #fff;
  outline: 1px solid #94a3b8; }
.legend .s { background: rgba(245,158,11,.3); border: 2px dashed var(--amber); }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
"""

_PICKER_JS: Final = """
export default function (component) {
  const { data, setStateValue, parentElement } = component;
  // Remove only this tool's previous output. Streamlit keeps the component's <style> in
  // the same shadow root: replaceChildren() deleted it and left the tool unstyled.
  // (parentElement is a shadow root, where ":scope >" matches nothing: walk its children.)
  for (const el of [...parentElement.children]) {
    if (el.classList.contains("fbt")) el.remove();
  }
  if (!data || !data.objects) return;
  const root = document.createElement("div");
  root.className = "fbt pick";
  const stage = document.createElement("div");
  stage.className = "stage";
  stage.style.aspectRatio = data.w + " / " + data.h;
  const img = document.createElement("img");
  img.src = data.src;
  img.alt = "Your photo with the detected objects outlined";
  stage.appendChild(img);
  const cards = document.createElement("div");
  cards.className = "cards";
  cards.setAttribute("role", "radiogroup");
  cards.setAttribute("aria-label", "Which object are you reporting?");
  let selected = data.selected, drawn = data.drawn, drawing = false;
  const boxes = [], buttons = [];
  const own = document.createElement("div");
  own.className = "box sel"; own.style.pointerEvents = "none";
  const place = (el, b) => {
    el.style.left = (b.x * 100) + "%"; el.style.top = (b.y * 100) + "%";
    el.style.width = (b.w * 100) + "%"; el.style.height = (b.h * 100) + "%";
  };
  const paint = () => {
    boxes.forEach((b, i) => {
      b.classList.toggle("sel", selected === i);
      b.classList.toggle("dim", selected !== null && selected !== i);
    });
    buttons.forEach((c) => {
      const on = Number(c.dataset.i) === selected;
      c.classList.toggle("sel", on);
      c.setAttribute("aria-checked", on ? "true" : "false");
    });
    own.remove();
    if (selected === data.drawnId && drawn) { place(own, drawn); stage.appendChild(own); }
    root.classList.toggle("drawing", drawing);
  };
  const choose = (i) => {
    drawing = false; selected = i; paint();
    setStateValue("choice", { selected: i, box: null });
  };
  data.objects.forEach((o, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "box";
    place(b, o);
    b.setAttribute("aria-label", (i + 1) + ": " + o.label);
    const n = document.createElement("span");
    n.className = "n"; n.textContent = String(i + 1);
    b.appendChild(n);
    b.addEventListener("click", () => choose(i));
    stage.appendChild(b); boxes.push(b);
    const c = document.createElement("button");
    c.type = "button"; c.className = "card"; c.dataset.i = String(i);
    c.setAttribute("role", "radio");
    const cn = document.createElement("span"); cn.className = "n"; cn.textContent = String(i + 1);
    const txt = document.createElement("span");
    const t = document.createElement("div"); t.className = "t"; t.textContent = o.label;
    const cc = document.createElement("div"); cc.className = "c";
    cc.textContent = "Detector score " + o.pct + "%";
    txt.append(t, cc); c.append(cn, txt);
    c.addEventListener("click", () => choose(i));
    cards.appendChild(c); buttons.push(c);
  });
  const draw = document.createElement("button");
  draw.type = "button"; draw.className = "card none"; draw.dataset.i = String(data.drawnId);
  draw.setAttribute("role", "radio");
  const dn = document.createElement("span"); dn.className = "n"; dn.textContent = "✎";
  const dt = document.createElement("div"); dt.className = "t";
  dt.textContent = "Draw a box myself";
  const dc = document.createElement("div"); dc.className = "c";
  dc.textContent = "Drag around your item";
  const dtx = document.createElement("span"); dtx.append(dt, dc);
  draw.append(dn, dtx);
  draw.addEventListener("click", () => { drawing = true; paint(); stage.scrollIntoView(
    { block: "nearest", behavior: "auto" }); });
  cards.appendChild(draw); buttons.push(draw);
  const at = (e) => {
    const r = stage.getBoundingClientRect(), one = (v) => Math.max(0, Math.min(1, v));
    return { x: one((e.clientX - r.left) / r.width), y: one((e.clientY - r.top) / r.height) };
  };
  stage.addEventListener("pointerdown", (e) => {
    if (!drawing) return;
    e.preventDefault();
    stage.setPointerCapture(e.pointerId);
    root.classList.add("busy");
    const start = at(e);
    const box = (p) => ({ x: Math.min(start.x, p.x), y: Math.min(start.y, p.y),
      w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y) });
    const move = (ev) => { place(own, box(at(ev))); stage.appendChild(own); };
    const up = (ev) => {
      stage.removeEventListener("pointermove", move);
      stage.removeEventListener("pointerup", up);
      stage.removeEventListener("pointercancel", up);
      root.classList.remove("busy");
      const b = box(at(ev));
      if (ev.type === "pointercancel" || b.w < data.minSide || b.h < data.minSide) {
        paint(); return;
      }
      drawn = b; drawing = false; selected = data.drawnId; paint();
      setStateValue("choice", { selected, box: b });
    };
    stage.addEventListener("pointermove", move);
    stage.addEventListener("pointerup", up);
    stage.addEventListener("pointercancel", up);
  });
  const none = document.createElement("button");
  none.type = "button"; none.className = "card none"; none.dataset.i = String(data.notListed);
  none.setAttribute("role", "radio");
  const nn = document.createElement("span"); nn.className = "n"; nn.textContent = "?";
  const nt = document.createElement("div"); nt.className = "t";
  nt.textContent = data.objects.length ? "Not in this list" : "The whole photo";
  const nc = document.createElement("div"); nc.className = "c";
  nc.textContent = "Use the whole photo";
  const ntx = document.createElement("span"); ntx.append(nt, nc);
  none.append(nn, ntx);
  none.addEventListener("click", () => choose(data.notListed));
  cards.appendChild(none); buttons.push(none);
  const hint = document.createElement("p");
  hint.className = "hint";
  hint.textContent = (data.objects.length ? "Click a numbered box or a card. " : "")
    + "Suggestions will describe only the object you choose. You can switch at any time.";
  root.append(stage, cards, hint);
  parentElement.appendChild(root);
  paint();
}
"""

_EDITOR_JS: Final = """
const HISTORY = new Map();  // photo digest -> {stack, at}: undo and redo across reruns
const NAMES = { person: "Person", face: "Face", code: "Code", card: "Card" };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export default function (component) {
  const { data, setStateValue, parentElement } = component;
  // Remove only this tool's previous output. Streamlit keeps the component's <style> in
  // the same shadow root: replaceChildren() deleted it and left the tool unstyled.
  // (parentElement is a shadow root, where ":scope >" matches nothing: walk its children.)
  for (const el of [...parentElement.children]) {
    if (el.classList.contains("fbt")) el.remove();
  }
  if (!data || !data.src) return;
  const W = data.w, H = data.h, MIN = 4;
  let h = HISTORY.get(data.digest);
  if (!h || !same(h.stack[h.at], data.regions)) {
    h = { stack: [data.regions], at: 0 };
    HISTORY.set(data.digest, h);
  }
  let regions = JSON.parse(JSON.stringify(data.regions));
  let active = null, preview = false;

  const root = document.createElement("div");
  root.className = "fbt ed";
  const bar = document.createElement("div");
  bar.className = "bar";
  const stage = document.createElement("div");
  stage.className = "stage";
  stage.style.aspectRatio = W + " / " + H;
  stage.tabIndex = 0;
  stage.setAttribute("aria-label",
    "Photo editor. Drag on the photo to add a blur area. With an area selected: arrow keys "
    + "move it, Shift and arrow keys resize it, Delete removes it.");
  const img = document.createElement("img");
  img.src = data.src; img.alt = "Your photo (not stored)";
  stage.appendChild(img);
  const legend = document.createElement("div");
  legend.className = "legend";
  const lm = document.createElement("span"); const im = document.createElement("i");
  im.className = "m"; lm.append(im, "Your areas");
  const ls = document.createElement("span"); const is = document.createElement("i");
  is.className = "s"; ls.append(is, "Suggested: not blurred until you accept it");
  legend.append(lm);
  if (data.initial.length) legend.append(ls);
  const status = document.createElement("p");
  status.className = "status"; status.setAttribute("role", "status");

  const button = (label, title, onClick) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = label; b.title = title;
    b.addEventListener("click", onClick);
    bar.appendChild(b);
    return b;
  };
  const commit = () => {
    regions = regions.map((r) => clamp(r));
    if (!same(h.stack[h.at], regions)) {
      h.stack = h.stack.slice(0, h.at + 1);
      h.stack.push(JSON.parse(JSON.stringify(regions)));
      h.at = h.stack.length - 1;
    }
    setStateValue("regions", regions);
    draw();
  };
  const restore = () => {
    regions = JSON.parse(JSON.stringify(h.stack[h.at]));
    active = null;
    setStateValue("regions", regions);
    draw();
  };
  const bAdd = button("+ Add area", "Add a blur area in the middle, then drag it into place",
    () => {
      if (regions.length >= data.max) return;
      preview = false;
      regions.push({ x: W * .375, y: H * .375, w: W * .25, h: H * .25, kind: "manual", on: true });
      active = regions.length - 1; commit(); stage.focus();
    });
  const bAll = button("Blur all suggested", "Accept every area the server suggested", () => {
    regions = regions.map((r) => ({ ...r, on: true })); active = null; commit();
  });
  bAll.hidden = !data.initial.length;
  const bUndo = button("↶ Undo", "Undo (Ctrl+Z)", () => { if (h.at > 0) { h.at--; restore(); } });
  const bRedo = button("↷ Redo", "Redo (Ctrl+Y)", () => {
    if (h.at < h.stack.length - 1) { h.at++; restore(); }
  });
  const bToggle = button("Blur this area", "Accept or reject the selected suggested area",
    () => { if (active !== null) { regions[active].on = !regions[active].on; commit(); } });
  const bDelete = button("Delete area", "Delete the selected area (Delete key)", () => remove());
  const bClear = button("Clear all", "Remove your areas and turn every suggestion off", () => {
    regions = regions.filter((r) => r.kind === "suggested").map((r) => ({ ...r, on: false }));
    active = null; commit();
  });
  bClear.classList.add("warn");
  const bReset = button("Reset", "Back to the server's suggestions only", () => {
    regions = JSON.parse(JSON.stringify(data.initial)); active = null; commit();
  });
  const bPreview = button("Preview", "Show the photo as it will be published", () => {
    preview = !preview; draw();
  });

  const clamp = (r) => {
    const x = Math.max(0, Math.min(W - 1, Math.round(r.x)));
    const y = Math.max(0, Math.min(H - 1, Math.round(r.y)));
    const w = Math.max(1, Math.min(W - x, Math.round(r.w)));
    const hh = Math.max(1, Math.min(H - y, Math.round(r.h)));
    return { ...r, x, y, w, h: hh };
  };
  const remove = () => {
    if (active === null) return;
    if (regions[active].kind === "suggested") regions[active].on = false;  // never lost
    else regions.splice(active, 1);
    active = null; commit();
  };
  const scale = () => stage.getBoundingClientRect().width / W;
  const point = (e) => {
    const box = stage.getBoundingClientRect(), s = box.width / W;
    return { x: (e.clientX - box.left) / s, y: (e.clientY - box.top) / s };
  };

  const draw = () => {
    root.classList.toggle("preview", preview);
    bPreview.classList.toggle("on", preview);
    bPreview.textContent = preview ? "Back to editing" : "Preview";
    const waiting = regions.filter((r) => r.kind === "suggested" && !r.on).length;
    const blurred = regions.filter((r) => r.on).length;
    bAll.disabled = waiting === 0;
    bAdd.disabled = regions.length >= data.max;
    status.classList.toggle("todo", waiting > 0);
    status.textContent = regions.length >= data.max ? "No more areas can be added."
      : (blurred === 0 ? "Nothing is blurred" : blurred + (blurred === 1 ? " area" : " areas")
        + " blurred") + (waiting ? " · " + waiting + (waiting === 1 ? " suggestion"
        : " suggestions") + " waiting for your decision" : "");
    bUndo.disabled = h.at === 0;
    bRedo.disabled = h.at >= h.stack.length - 1;
    const sel = active === null ? null : regions[active];
    bDelete.disabled = sel === null;
    bToggle.disabled = !sel || sel.kind !== "suggested";
    bToggle.classList.toggle("go", !bToggle.disabled && !sel.on);
    bToggle.textContent = sel && sel.kind === "suggested" && sel.on ? "Don't blur this area"
      : "Blur this area";
    stage.querySelectorAll(".r, .draft").forEach((n) => n.remove());
    let manual = 0, suggested = 0;
    regions.forEach((r, i) => {
      const d = document.createElement("div");
      const number = r.kind === "suggested" ? (NAMES[r.label] || "Private") + "? " + (++suggested)
        : String(++manual);
      d.className = "r " + r.kind + (r.on ? " on" : " off") + (i === active ? " active" : "");
      d.style.left = (r.x / W * 100) + "%"; d.style.top = (r.y / H * 100) + "%";
      d.style.width = (r.w / W * 100) + "%"; d.style.height = (r.h / H * 100) + "%";
      const tag = document.createElement("span");
      tag.className = "tag"; tag.textContent = number;
      d.appendChild(tag);
      d.addEventListener("pointerdown", (e) => startMove(e, i));
      if (i === active && !preview) {
        ["nw", "ne", "sw", "se"].forEach((c) => {
          const k = document.createElement("span");
          k.className = "h " + c;
          k.addEventListener("pointerdown", (e) => startResize(e, i, c));
          d.appendChild(k);
        });
      }
      stage.appendChild(d);
    });
  };

  const track = (e, onMove, onUp) => {
    e.preventDefault(); e.stopPropagation();
    // Always the stage: areas are redrawn while they move, and a removed element cannot
    // hold the pointer.
    const target = stage;
    target.setPointerCapture(e.pointerId);
    const move = (ev) => onMove(ev);
    const up = (ev) => {
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerup", up);
      target.removeEventListener("pointercancel", up);
      onUp(ev);
    };
    target.addEventListener("pointermove", move);
    target.addEventListener("pointerup", up);
    target.addEventListener("pointercancel", up);
  };
  const startMove = (e, i) => {
    if (preview) return;
    // An undecided suggestion never blocks drawing over it: a tap selects it, a drag draws.
    if (regions[i].kind === "suggested" && !regions[i].on && i !== active) {
      startDraw(e, i); return;
    }
    active = i; draw();
    const start = point(e), r0 = { ...regions[i] };
    let moved = false;
    track(e, (ev) => {
      const p = point(ev);
      const dx = p.x - start.x, dy = p.y - start.y;
      if (Math.abs(dx) + Math.abs(dy) > 1) moved = true;
      regions[i] = clamp({ ...r0, x: Math.max(0, Math.min(W - r0.w, r0.x + dx)),
        y: Math.max(0, Math.min(H - r0.h, r0.y + dy)) });
      const d = stage.querySelectorAll(".r")[i];
      if (d) { d.style.left = (regions[i].x / W * 100) + "%";
        d.style.top = (regions[i].y / H * 100) + "%"; }
    }, () => { if (moved) commit(); else draw(); });
  };
  const startResize = (e, i, corner) => {
    const r0 = { ...regions[i] };
    track(e, (ev) => {
      const p = point(ev);
      let x1 = r0.x, y1 = r0.y, x2 = r0.x + r0.w, y2 = r0.y + r0.h;
      if (corner.includes("w")) x1 = Math.min(p.x, x2 - MIN);
      if (corner.includes("e")) x2 = Math.max(p.x, x1 + MIN);
      if (corner.includes("n")) y1 = Math.min(p.y, y2 - MIN);
      if (corner.includes("s")) y2 = Math.max(p.y, y1 + MIN);
      regions[i] = clamp({ ...r0, x: x1, y: y1, w: x2 - x1, h: y2 - y1 });
      const d = stage.querySelectorAll(".r")[i];
      if (d) { d.style.left = (regions[i].x / W * 100) + "%";
        d.style.top = (regions[i].y / H * 100) + "%";
        d.style.width = (regions[i].w / W * 100) + "%";
        d.style.height = (regions[i].h / H * 100) + "%"; }
    }, () => commit());
  };
  const startDraw = (e, tapped) => {
    if (regions.length >= data.max) { active = tapped; draw(); return; }
    const start = point(e);
    const draft = document.createElement("div");
    draft.className = "draft";
    stage.appendChild(draft);
    let end = start;
    track(e, (ev) => {
      end = point(ev);
      const x = Math.min(start.x, end.x), y = Math.min(start.y, end.y);
      draft.style.left = (x / W * 100) + "%"; draft.style.top = (y / H * 100) + "%";
      draft.style.width = (Math.abs(end.x - start.x) / W * 100) + "%";
      draft.style.height = (Math.abs(end.y - start.y) / H * 100) + "%";
    }, () => {
      draft.remove();
      const w = Math.abs(end.x - start.x), hh = Math.abs(end.y - start.y);
      if (w * scale() < 6 || hh * scale() < 6) { active = tapped; draw(); return; }
      regions.push({ x: Math.min(start.x, end.x), y: Math.min(start.y, end.y), w, h: hh,
        kind: "manual", on: true });
      active = regions.length - 1;
      commit();
    });
  };
  stage.addEventListener("pointerdown", (e) => {
    if (!preview && (e.target === stage || e.target === img)) startDraw(e, null);
  });
  stage.addEventListener("keydown", (e) => {
    if ((e.key === "Delete" || e.key === "Backspace") && active !== null) {
      e.preventDefault(); remove();
    } else if (e.key.startsWith("Arrow") && active !== null && !preview) {
      e.preventDefault();
      const step = Math.max(1, Math.round(W / 100)), r = regions[active];
      const dx = e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0;
      const dy = e.key === "ArrowDown" ? step : e.key === "ArrowUp" ? -step : 0;
      regions[active] = e.shiftKey
        ? { ...r, w: Math.max(MIN, r.w + dx), h: Math.max(MIN, r.h + dy) }
        : { ...r, x: Math.max(0, Math.min(W - r.w, r.x + dx)),
            y: Math.max(0, Math.min(H - r.h, r.y + dy)) };
      commit();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault(); if (h.at > 0) { h.at--; restore(); }
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
      e.preventDefault(); if (h.at < h.stack.length - 1) { h.at++; restore(); }
    }
  });
  root.append(bar, stage, status, legend);
  parentElement.appendChild(root);
  draw();
}
"""

_picker = st.components.v2.component(
    "findback_object_picker", css=_CSS, js=_PICKER_JS, isolate_styles=True
)
_editor = st.components.v2.component(
    "findback_blur_editor", css=_CSS, js=_EDITOR_JS, isolate_styles=True
)


class BlurArea(TypedDict):
    """One area in the editor, in pixels of the server's resized photo."""

    x: int
    y: int
    w: int
    h: int
    kind: Literal["manual", "suggested"]
    on: bool
    label: str  # what a suggestion may show ("face", ...); empty for the user's own areas


@dataclass(frozen=True)
class Choice:
    """What the user is reporting: an object's index, :data:`NOT_LISTED` or :data:`DRAWN`."""

    selected: int
    box: DetectionBox | None = None  # only for DRAWN


def object_picker(
    key: str,
    src: str,
    objects: Sequence[DetectedObject],
    width: int,
    height: int,
    current: Choice | None,
) -> Choice | None:
    """The user's choice, or ``current`` until they make one."""
    box = current.box if current is not None else None
    result = _picker(
        key=key,
        data={
            "src": src,
            "w": width,
            "h": height,
            "notListed": NOT_LISTED,
            "drawnId": DRAWN,
            "minSide": MIN_DRAWN_SIDE,
            "selected": None if current is None else current.selected,
            "drawn": None
            if box is None
            else {"x": box.x, "y": box.y, "w": box.width, "h": box.height},
            "objects": [
                {
                    "label": o.label,
                    "pct": round(o.confidence * 100),
                    "x": o.box.x,
                    "y": o.box.y,
                    "w": o.box.width,
                    "h": o.box.height,
                }
                for o in objects
            ],
        },
        default={"choice": None},
        on_choice_change=lambda: None,
    )
    return parsed_choice(_get(result, "choice"), len(objects)) or current


def parsed_choice(value: object, count: int) -> Choice | None:
    """A choice sent by the browser, or ``None`` if it is not a usable one."""
    if not isinstance(value, dict):
        return None
    selected = value.get("selected")
    if not isinstance(selected, int) or isinstance(selected, bool):
        return None
    if selected == DRAWN:
        box = drawn_box(value.get("box"))
        return None if box is None else Choice(DRAWN, box)
    return Choice(selected) if NOT_LISTED <= selected < count else None


def drawn_box(value: object) -> DetectionBox | None:
    """A hand-drawn box, clipped to the photo; ``None`` if it is not one or is too small."""
    if not isinstance(value, dict):
        return None
    try:
        x, y = (min(1.0, max(0.0, float(value[name]))) for name in ("x", "y"))
        width, height = min(1.0 - x, float(value["w"])), min(1.0 - y, float(value["h"]))
        if width < MIN_DRAWN_SIDE or height < MIN_DRAWN_SIDE:
            return None
        return DetectionBox(x=x, y=y, width=width, height=height)
    except (KeyError, TypeError, ValueError):
        return None


def suggested_areas(regions: Sequence[Region]) -> list[BlurArea]:
    """The server's suggestions as editor areas, switched off: the user decides on each."""
    return [
        BlurArea(
            x=r.x,
            y=r.y,
            w=r.width,
            h=r.height,
            kind="suggested",
            on=False,
            label=(r.kind or "") if isinstance(r, SuggestedRegion) else "",
        )
        for r in regions
    ]


@dataclass(frozen=True)
class BlurResult:
    """``regions``: the areas to blur, in server pixels. ``undecided``: suggestions left off."""

    regions: list[Region]
    undecided: int


def blur_editor(
    key: str,
    digest: str,
    src: str,
    width: int,
    height: int,
    suggestions: Sequence[Region],
    max_areas: int,
) -> BlurResult:
    """The areas to blur: accepted suggestions and the user's own."""
    initial = suggested_areas(suggestions)
    saved = st.session_state.get(key + "-value")
    current = saved if isinstance(saved, list) else initial
    result = _editor(
        key=key,
        data={
            "src": src,
            "digest": digest,
            "w": width,
            "h": height,
            "max": max_areas,
            "initial": initial,
            "regions": current,
        },
        default={"regions": current},
        on_regions_change=lambda: None,
    )
    value = _get(result, "regions")
    areas = value if isinstance(value, list) else current
    st.session_state[key + "-value"] = areas
    undecided = sum(
        1 for a in areas if isinstance(a, dict) and a.get("kind") == "suggested" and not a.get("on")
    )
    return BlurResult(chosen_regions(areas, width, height), undecided)


def chosen_regions(areas: Sequence[Any], width: int, height: int) -> list[Region]:
    """Switched-on areas as contract regions, clipped to the photo. Bad entries are skipped."""
    regions: list[Region] = []
    for area in areas:
        if not isinstance(area, dict) or area.get("on") is not True:
            continue
        try:
            x = max(0, min(width - 1, int(area["x"])))
            y = max(0, min(height - 1, int(area["y"])))
            w = max(1, min(width - x, int(area["w"])))
            h = max(1, min(height - y, int(area["h"])))
        except (KeyError, TypeError, ValueError):
            continue
        regions.append(Region(x=x, y=y, width=w, height=h))
    return regions


def _get(result: object, name: str) -> object:
    if isinstance(result, dict):
        return result.get(name)
    return getattr(result, name, None)
