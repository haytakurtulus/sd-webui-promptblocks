"""Scenario: design notes section 44 in the real management tab - the "Weights" chart panel (closed = nothing
drawn; slices, list, hover card, grey grid, separate mode, equal / single-block / HTML-like categories, refresh
after Save / Disable shown / Refresh, category choice kept) and the `:weight` quick filter; section 46: the panel's
weight filter box (shared case table tests/weight_filter_cases.json run against the JS parser, filtered pie / list,
count line, real percents, no-match / malformed lines, kept / cleared) and `:weight>N` in the search box.

Starts preview_tab.py (with extra blocks: PB_EXTRA_BLOCKS) and a headless browser itself (both stopped at the
end). Writes screenshots weights_*.png into the scratch screenshots folder. Exit code 0 = all passed.
"""
import base64
import json
import os
import shutil

import devenv
from scenario_lib import (DATA_FILE, TAB_URL, after_event, check, check_page_errors, ctrl_s, disk, dropdown_pick, idle,
                          key, load_tab, press, run_part, sent, settle, finish, wait_for)

XSS_CAT = "<img src=x onerror=window.__xss=1>"
ENTITY_NAME = "&lt;b&gt;x"  # would show as "<b>x" (or bold) if it were inserted as HTML
WEIGHTED = {"b000": 12, "b001": 8, "b002": 5, "b003": 5, "b004": 3, "b005": 2, "b006": 2, "b007": 1.5, "b008": 0.5,
            "b009": 0.1, "b010": 4, "b011": 6, "b012": 2.5, "b013": 0.25}


def _extra():
    extra = {}
    for i in range(156):
        n = "b%03d" % i
        extra[n] = {"category": "Big", "text": "t"}
        if n in WEIGHTED:
            extra[n]["weight"] = WEIGHTED[n]
    for i in range(3):
        extra["o%03d" % i] = {"category": "Big", "text": "t", "active": False}
    extra["o000"]["weight"] = 7
    extra["very_long_block_name_for_the_narrow_sidebar"] = {"category": "Big", "text": "t", "weight": 9}
    for n in ("e1", "e2", "e3", "e4"):
        extra[n] = {"category": "Equal", "text": "t"}
    extra["solo"] = {"category": "Single", "text": "t", "weight": 2}
    extra["x1"] = {"category": XSS_CAT, "text": "t", "weight": 2}
    extra[ENTITY_NAME] = {"category": XSS_CAT, "text": "t", "weight": 3}
    extra["onlyoff"] = {"category": "AllOff", "text": "t", "weight": 2, "active": False}
    return extra


PANEL = """const root = document.querySelector('#pb_weights .pb-w-root');
const t = s => { const e = root.querySelector(s); return e && !e.hidden ? e.textContent.trim() : null; };
const sel = root.querySelector('select');
return {children: root.children.length, cat: sel ? sel.value : null,
  cats: sel ? [...sel.options].map(o => o.textContent) : null,
  slices: [...root.querySelectorAll('.pb-w-slice')].map(e => ({k: e.getAttribute('data-w'), tag: e.tagName,
      fill: getComputedStyle(e).fill, hot: e.classList.contains('pb-w-hot')})),
  rows: [...root.querySelectorAll('.pb-w-row')].map(r => ({t: [...r.children].map(c => c.textContent),
      off: r.classList.contains('pb-w-off'), hot: r.classList.contains('pb-w-hot'),
      sw: getComputedStyle(r.querySelector('.pb-w-swatch')).backgroundColor})),
  cells: [...root.querySelectorAll('.pb-w-cell')].map(c => c.textContent.trim()),
  gridShown: !!root.querySelector('.pb-w-grid') && !root.querySelector('.pb-w-grid').hidden,
  frames: root.querySelectorAll('.pb-w-frame').length,
  card: t('.pb-w-card'), equal: t('.pb-w-equal'), foot: t('.pb-w-foot'), empty: t('.pb-w-empty'),
  filter: root.querySelector('.pb-w-filter') ? root.querySelector('.pb-w-filter').value : null,
  hint: t('.pb-w-hint'), shown: t('.pb-w-shown')};"""

# Screen point inside a slice (real pointer position): middle of its arc, 0.7 R from the centre.
POINT = """const e = [...document.querySelectorAll('#pb_weights .pb-w-slice')].find(x => x.getAttribute('data-w') === %s);
if (!e) return null;
e.scrollIntoView({block: 'center'});
let x = 100, y = 130;
if (e.tagName === 'path') {
  const n = e.getAttribute('d').match(/-?[0-9.]+/g).map(Number);
  const a = Math.atan2(n[3] - 100, n[2] - 100);
  let z = Math.atan2(n[10] - 100, n[9] - 100);
  if (z <= a) z += 2 * Math.PI;
  x = 100 + 67 * Math.cos((a + z) / 2); y = 100 + 67 * Math.sin((a + z) / 2);
}
const p = new DOMPoint(x, y).matrixTransform(e.ownerSVGElement.getScreenCTM());
return [p.x, p.y];"""


async def panel(b):
    return await b.js(PANEL)


async def move(b, x, y):
    await b.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)


async def hover_slice(b, k):
    p = await b.js(POINT % json.dumps(k))
    assert p, "no slice " + k
    await move(b, *p)
    return p


async def hover_sel(b, selector):
    box = await b.js("const e = document.querySelector(%s); e.scrollIntoView({block: 'center'});"
                     "const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2];"
                     % json.dumps(selector))
    await move(b, *box)


async def click_slice(b, k):
    x, y = await hover_slice(b, k)
    for t in ("mousePressed", "mouseReleased"):
        await b.cmd("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)


async def choose(b, cat):
    # A native <select>: its list is drawn by the OS, so the choice is made by value + change event.
    await b.js("const s = document.querySelector('#pb_weights select'); s.value = %s;"
               "s.dispatchEvent(new Event('change', {bubbles: true})); return 1;" % json.dumps(cat))


async def toggle_panel(b, want_open):
    await b.click("#pb_weights_acc > .label-wrap")
    cond = "return !!document.querySelector('#pb_weights .pb-w-slice');" if want_open \
        else "return document.querySelector('#pb_weights .pb-w-root').children.length === 0;"
    return await wait_for(b, cond, 10)


async def wait_panel(b, test, timeout=10):
    """Poll the panel state until test(state) is true; returns the last state."""
    import asyncio
    for _ in range(int(timeout / 0.05)):
        p = await panel(b)
        if test(p):
            return p
        await asyncio.sleep(0.05)
    return await panel(b)


async def set_number(b, selector, value):
    await b.click(selector)
    await b.js("const e = document.querySelector(%s); e.focus(); e.select(); return 1;" % json.dumps(selector))
    await b.cmd("Input.insertText", text=value)
    await settle(b)


async def set_search(b, text):
    sel = "#pb_search textarea, #pb_search input"
    await b.click(sel)
    await b.js("const e = document.querySelector(%s); e.focus(); e.select(); return 1;" % json.dumps(sel))
    before = await sent(b)
    await b.cmd("Input.insertText", text=text)
    await after_event(b, before)


async def shot(b, name):
    """Screenshot of the sidebar column from the bulk buttons down."""
    r = await b.js("const a = document.querySelector('#pb_browser_bulk').getBoundingClientRect();"
                   "const c = document.querySelector('#pb_weights_acc').getBoundingClientRect();"
                   "const w = document.querySelector('#pb_browser').getBoundingClientRect();"
                   "return [w.left + scrollX - 8, a.top + scrollY - 8, w.width + 16, c.bottom - a.top + 16, w.width];")
    res = await b.cmd("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                      clip={"x": r[0], "y": r[1], "width": r[2], "height": r[3], "scale": 1.5})
    path = devenv.scratch_dir(devenv.SHOT_DIR) / name
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(res["data"]))
    print("screenshot %s (sidebar %d px)" % (path, r[4]), flush=True)


def slice_keys(p):
    return [s["k"] for s in p["slices"]]


CASES_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "tests", "weight_filter_cases.json")
FILTER = "#pb_weights .pb-w-filter"


def pct(fraction, digits=None):
    """The panel's percent() text for a fraction."""
    p = 100 * fraction
    text = ("%." + str(digits if digits is not None else (2 if p < 10 else 1)) + "f") % p
    return text.rstrip("0").rstrip(".") + "%"


async def set_filter(b, text):
    """Type into the Weights panel's filter box (replacing its content), like a user."""
    await b.js("const e = document.querySelector(%s); e.focus(); e.select(); return 1;" % json.dumps(FILTER))
    if text:
        await b.cmd("Input.insertText", text=text)
    else:  # delete the selection
        await b.cmd("Input.dispatchKeyEvent", type="keyDown", key="Backspace", code="Backspace",
                    windowsVirtualKeyCode=8, commands=["deleteBackward"])
        await b.cmd("Input.dispatchKeyEvent", type="keyUp", key="Backspace", code="Backspace", windowsVirtualKeyCode=8)


async def main(b):
    # Some real thumbnails for the Big blocks (copies of rin's).
    thumbs = os.path.join(os.path.dirname(DATA_FILE), "thumbs")
    src = os.path.join(thumbs, "rin.webp")
    if os.path.exists(src):
        for i in range(0, 156, 2):
            shutil.copyfile(src, os.path.join(thumbs, "b%03d.webp" % i))
    check(os.path.exists(src), "W0 scratch thumbnails present", thumbs)
    await load_tab(b)

    # 1. Closed: nothing drawn, also after data changes were fetched.
    p = await panel(b)
    check(p["children"] == 0 and p["slices"] == [], "W1 panel closed: nothing drawn", p["children"])

    # 2. Open: initial category = the largest (blank form); slices and list match the data.
    check(await toggle_panel(b, True), "W2 panel opens and draws")
    p = await panel(b)
    changed = dict(WEIGHTED, very_long_block_name_for_the_narrow_sidebar=9)
    order = sorted(changed, key=lambda n: (-changed[n], n))
    total = sum(changed.values()) + 142
    check(p["cat"] == "Big" and "Big (157)" in p["cats"] and not any(c.startswith("AllOff") for c in p["cats"]),
          "W2b largest category chosen; only categories with active blocks listed", p["cats"])
    check(slice_keys(p) == ["b:" + n for n in order] + ["grey"], "W2c one slice per changed weight, grey last",
          slice_keys(p))
    fills = [s["fill"] for s in p["slices"]]
    check(len(set(fills)) == len(fills), "W2d every slice colour is distinct", fills)
    check([r["t"][1] for r in p["rows"]] == order + ["o000 (off)"], "W2e list: largest first, inactive last",
          [r["t"] for r in p["rows"]])
    want = "%s%%" % ("%.2f" % (100 * 12 / total)).rstrip("0").rstrip(".")
    check(p["rows"][0]["t"][1:] == ["b000", "12", want] and p["rows"][0]["sw"] == p["slices"][0]["fill"],
          "W2f row: slice colour, weight, percent", [p["rows"][0], want])
    off = p["rows"][-1]
    check(off["off"] and off["t"][2:] == ["7", ""], "W2g inactive row: dimmed, weight, no percent", off)
    check(p["foot"] == "3 inactive blocks. Base chance from weights; bans can change it.", "W2h footer", p["foot"])

    # 3. Hover card (fixed place), both directions of the highlight.
    top = "return document.querySelector('#pb_weights .pb-w-list').getBoundingClientRect().top + scrollY;"
    top0 = await b.js(top)
    await hover_slice(b, "b:b000")
    p = await wait_panel(b, lambda q: "b000" in (q["card"] or ""))
    check(p["card"] == "b000weight 12, " + want, "W3 hover a coloured slice: name, weight, chance", p["card"])
    check(p["rows"][0]["hot"] and p["frames"] == 1, "W3b its row is highlighted", p["rows"][0])
    got_img = await wait_for(b, "const i = document.querySelector('#pb_weights .pb-w-card img');"
                                "return !!i && i.complete && i.naturalWidth > 0 && i.src.includes('/promptblocks/thumb/b000?v=');", 10)
    check(got_img, "W3c card shows the thumbnail")
    await hover_slice(b, "grey")
    p = await wait_panel(b, lambda q: "142 blocks" in (q["card"] or ""))
    each = "%s%%" % ("%.2f" % (100 / total)).rstrip("0").rstrip(".")
    tot = "%s%%" % ("%.1f" % (100 * 142 / total)).rstrip("0").rstrip(".")
    check(p["card"] == "142" + "142 blocks, weight 1,%s each, %s total" % (each, tot), "W3d hover the grey slice",
          p["card"])
    check(await b.js(top) == top0, "W3e the card causes no layout jump", [top0, await b.js(top)])
    await hover_sel(b, "#pb_weights .pb-w-row:nth-child(2)")
    p = await wait_panel(b, lambda q: "very_long" in (q["card"] or ""))
    check("very_long" in p["card"] and p["slices"][1]["hot"] and p["frames"] == 1, "W3f hover a row: slice + card",
          p["card"])
    check(await b.js("return !!document.querySelector('#pb_weights .pb-w-card .pb-w-tile');"),
          "W3g a block without thumbnail gets an initials tile")
    await hover_sel(b, "#pb_weights .pb-w-row:last-child")
    p = await wait_panel(b, lambda q: "o000" in (q["card"] or ""))
    check(p["card"].endswith("o000weight 7 (off)") and p["frames"] == 0, "W3h inactive row: card, no slice", p["card"])

    # Keyboard: one tab stop per group, arrows move, focus shows the card.
    stops = await b.js("return [...document.querySelectorAll('#pb_weights .pb-w-pie, #pb_weights .pb-w-list')]"
                       ".map(g => g.querySelectorAll('[tabindex=\"0\"]').length);")
    check(stops == [1, 1], "W3i one tab stop per group", stops)
    await move(b, 5, 5)
    await b.js("document.querySelector('#pb_weights .pb-w-slice').focus(); return 1;")
    p = await wait_panel(b, lambda q: (q["card"] or "").startswith("b000"))
    check(p["card"].startswith("b000"), "W3j keyboard focus shows the card", p["card"])
    await key(b, "ArrowLeft")  # wraps to the last slice (grey)
    p = await wait_panel(b, lambda q: "142 blocks" in (q["card"] or ""))
    check("142 blocks" in p["card"], "W3k arrow key moves to the next slice", p["card"])
    await key(b, "Enter")
    p = await wait_panel(b, lambda q: q["gridShown"])
    check(p["gridShown"] and p["frames"] == 1, "W3l Enter on the grey slice opens its grid", p["gridShown"])
    await key(b, "Enter")
    p = await wait_panel(b, lambda q: not q["gridShown"])
    check(not p["gridShown"], "W3m Enter again closes it")

    # 4. Grey click toggles the grid; thumbnails far down are not loaded yet.
    await click_slice(b, "grey")
    p = await wait_panel(b, lambda q: q["gridShown"])
    check(p["gridShown"] and len(p["cells"]) == 142 and p["cells"][0].endswith("b014"), "W4 grey click opens the grid",
          [len(p["cells"]), p["cells"][:2]])
    lazy = await b.js("const i = [...document.querySelectorAll('#pb_weights .pb-w-cell img')];"
                      "return [i.length, i.every(x => x.loading === 'lazy')];")
    check(lazy == [71, True], "W4b grid thumbnails are lazy", lazy)
    await hover_sel(b, "#pb_weights .pb-w-cell")
    p = await wait_panel(b, lambda q: "b014" in (q["card"] or ""))
    check("b014weight 1" in p["card"] and p["slices"][-1]["hot"], "W4c grid cell: its card, grey slice highlighted",
          p["card"])
    await click_slice(b, "grey")
    p = await wait_panel(b, lambda q: not q["gridShown"])
    check(not p["gridShown"] and p["cells"] == [], "W4d grey click closes the grid")

    # 5. Separate mode: one slice per block, fast.
    ms = await b.js("const c = document.querySelector('#pb_weights input[type=checkbox]'); const out = [];"
                    "for (let i = 0; i < 5; i++) { const t0 = performance.now(); c.click();"
                    "document.querySelector('#pb_weights').getBoundingClientRect(); out.push(performance.now() - t0);"
                    "if (i < 4) c.click(); } return out;")
    t_paint = await b.js("const c = document.querySelector('#pb_weights input[type=checkbox]'); c.click();"
                         "await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));"
                         "const t0 = performance.now(); c.click();"
                         "await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));"
                         "return performance.now() - t0;")
    p = await panel(b)
    print("separate mode, %d slices: draw + layout ms (5 runs) %s; click to painted %.1f ms"
          % (len(p["slices"]), [round(x, 1) for x in ms], t_paint), flush=True)
    check(len(p["slices"]) == 157 and "grey" not in slice_keys(p), "W5 separate mode: 157 slices, no grey group",
          len(p["slices"]))
    check(max(ms) < 100, "W5b 157 slices are drawn quickly", ms)
    await hover_slice(b, "b:b100")
    p = await wait_panel(b, lambda q: "b100" in (q["card"] or ""))
    check("b100weight 1, " + each in p["card"], "W5c hover a weight-1 slice", p["card"])
    await b.click("#pb_weights input[type=checkbox]")
    p = await wait_panel(b, lambda q: len(q["slices"]) == 16)
    check(len(p["slices"]) == 16, "W5d back to the grey slice", len(p["slices"]))

    # 6. All-equal, single-block and HTML-like categories.
    await choose(b, "Equal")
    p = await panel(b)
    check([(s["k"], s["tag"]) for s in p["slices"]] == [("grey", "circle")]
          and p["equal"] == "All blocks equal: 1 in 4" and p["rows"] == [], "W6 all-equal category: grey circle", p)
    await hover_slice(b, "grey")
    p = await wait_panel(b, lambda q: "4 blocks" in (q["card"] or ""))
    check(p["card"] == "44 blocks, weight 1,25% each, 100% total", "W6b its card", p["card"])
    await choose(b, "Single")
    p = await panel(b)
    box = await b.js("const r = document.querySelector('#pb_weights .pb-w-slice').getBBox(); return [r.width, r.height];")
    check([(s["k"], s["tag"]) for s in p["slices"]] == [("b:solo", "circle")] and box == [192, 192]
          and p["rows"][0]["t"][1:] == ["solo", "2", "100%"] and p["equal"] is None,
          "W6c single block: a full visible circle", [p["slices"], box, p["rows"]])
    await choose(b, XSS_CAT)
    p = await panel(b)
    check(p["cat"] == XSS_CAT and XSS_CAT + " (2)" in p["cats"]
          and [r["t"][1] for r in p["rows"]] == [ENTITY_NAME, "x1"],
          "W6d HTML-like category / block names shown as text", [p["cats"], p["rows"]])
    await hover_slice(b, "b:" + ENTITY_NAME)
    p = await wait_panel(b, lambda q: ENTITY_NAME in (q["card"] or ""))
    check(ENTITY_NAME in p["card"], "W6e HTML-like block name in the card", p["card"])
    bad = await b.js("return [typeof window.__xss, document.querySelectorAll('#pb_weights img[onerror]').length];")
    check(bad == ["undefined", 0], "W6f nothing was interpreted as HTML", bad)

    # 7. The choice survives a refresh and reopening.
    await press(b, "#pb_refresh_btn")
    check((await panel(b))["cat"] == XSS_CAT, "W7 category kept after Refresh")
    check(await toggle_panel(b, False), "W7b closing removes everything")
    await toggle_panel(b, True)
    check((await panel(b))["cat"] == XSS_CAT, "W7c category kept after reopening")

    # 8. Saving a changed weight updates the open panel - twice, so the status text of the second save is
    #    the same as before and no gallery caption changes.
    await choose(b, "PCharacter")
    p = await panel(b)
    check(slice_keys(p) == ["b:rin", "grey"], "W8 PCharacter: rin + grey", slice_keys(p))
    await dropdown_pick(b, "rin")
    await b.click("#pb_pick_settings > .label-wrap")
    await wait_for(b, "return document.querySelector('#pb_weight input').offsetParent !== null;", 10)
    for value, pct in (("4", "80%"), ("9", "90%"), ("19", "95%")):
        await set_number(b, "#pb_weight input", value)
        await ctrl_s(b)
        p = await wait_panel(b, lambda q: q["rows"] and q["rows"][0]["t"][2] == value)
        check(p["rows"][0]["t"][1:] == ["rin", value, pct] and p["cat"] == "PCharacter",
              "W8b saving weight %s updates the open panel" % value, p["rows"])
    check(disk()["blocks"]["rin"].get("weight") == 19, "W8c on disk")

    # 9. Deactivating (Save) updates it; then Disable shown.
    await b.click("#pb_active input")
    await settle(b)
    await ctrl_s(b)
    p = await wait_panel(b, lambda q: slice_keys(q) == ["grey"])
    check(slice_keys(p) == ["grey"] and p["rows"][0]["off"] and p["rows"][0]["t"][1] == "rin (off)"
          and p["foot"].startswith("2 inactive blocks."), "W9 deactivating moves rin to the dimmed rows", p)
    await b.click("#pb_active input")
    await settle(b)
    await ctrl_s(b)
    p = await wait_panel(b, lambda q: slice_keys(q) == ["b:rin", "grey"])
    check(slice_keys(p) == ["b:rin", "grey"], "W9b activating brings the slice back", slice_keys(p))
    await set_search(b, "saber")
    await press(b, "#pb_disable_shown_btn")
    p = await wait_panel(b, lambda q: slice_keys(q) == ["b:rin"])
    check(slice_keys(p) == ["b:rin"], "W9c Disable shown updates the panel", slice_keys(p))

    # 10. Refresh after a hand edit of a weight only (no caption / status change).
    with open(DATA_FILE, encoding="utf-8") as fh:
        data = json.load(fh)
    data["blocks"]["rin"]["weight"] = 6
    with open(DATA_FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    await press(b, "#pb_refresh_btn")
    p = await wait_panel(b, lambda q: q["rows"] and q["rows"][0]["t"][2] == "6")
    check(p["rows"][0]["t"][2] == "6", "W10 Refresh shows a hand-edited weight", p["rows"])

    # 11. Another tab hides it (nothing drawn), coming back draws again with the choice kept. A category without
    #     active blocks falls back to the initial rule.
    await b.js("[...document.querySelectorAll('button[role=tab]')].find(x => x.textContent.trim() === 'Other tab').click();"
               "return 1;")
    await wait_panel(b, lambda q: q["children"] == 0)
    check((await panel(b))["children"] == 0, "W11 hidden with the tab: nothing drawn")
    await b.js("[...document.querySelectorAll('button[role=tab]')].find(x => x.textContent.trim() === 'PromptBlocks').click();"
               "return 1;")
    p = await wait_panel(b, lambda q: len(q["slices"]) > 0)
    check(p["cat"] == "PCharacter", "W11b back: category kept", p["cat"])
    await set_search(b, "rin")
    await press(b, "#pb_disable_shown_btn")
    p = await wait_panel(b, lambda q: q["cat"] != "PCharacter")
    check(p["cat"] == "Big", "W11c category gone: initial rule (form category not listed -> largest)", p["cat"])
    await choose(b, "Equal")
    await dropdown_pick(b, "swimsuit")
    check((await panel(b))["cat"] == "Equal", "W11d opening a block keeps the choice")

    # 12. :weight quick filter in the browser.
    await set_search(b, ":weight solo")
    caps = await b.js("return [...document.querySelectorAll('#pb_gallery img')].map(i => i.alt);")
    check(caps == ["solo"], "W12 :weight with a text term", caps)
    await set_search(b, ":weight rin")
    caps = await b.js("return [...document.querySelectorAll('#pb_gallery img')].map(i => i.alt);")
    check(caps == ["rin (off)"], "W12b :weight lists inactive blocks too", caps)
    await check_page_errors(b)


async def filtered(b):
    """Section 46: the panel's weight filter box, the shared case table, `:weight>N` in the search box, and
    screenshots with a filter applied."""
    thumbs = os.path.join(os.path.dirname(DATA_FILE), "thumbs")
    for i in range(0, 156, 2):
        shutil.copyfile(os.path.join(thumbs, "rin.webp"), os.path.join(thumbs, "b%03d.webp" % i))
    await load_tab(b)
    with open(CASES_FILE, encoding="utf-8") as fh:
        cases = json.load(fh)
    # F1. The JS parser against the same table as pytest.
    bad = await b.js("""const W = window.PromptBlocks.weights, c = %s, bad = [];
const same = (got, want) => want === null || want === "empty" ? got === want
    : Array.isArray(got) && got.length === 2 && got[0] === want[0] && got[1] === want[1];
for (const [t, want] of c.terms) {
  if (!same(W.parseWeightTerm(t), want)) bad.push(["term", t, W.parseWeightTerm(t)]);
  if (t.toLowerCase().startsWith(':weight') && t === t.trim() && !same(W.parseWeightFilter(t), want))
    bad.push(["panel-term", t, W.parseWeightFilter(t)]);
}
for (const [t, want] of c.panel) if (!same(W.parseWeightFilter(t), want)) bad.push(["panel", t, W.parseWeightFilter(t)]);
for (const [op, n, w, want] of c.compare) if (W.weightMatches(w, op, n) !== want) bad.push(["compare", op, n, w]);
return [bad, c.terms.length + c.panel.length + c.compare.length];""" % json.dumps(cases))
    check(bad[0] == [], "F1 JS parser passes the shared case table (%d cases)" % bad[1], bad[0])

    # F2. Unfiltered reference, then ">5": only matching slices / rows, real percents, count line.
    check(await toggle_panel(b, True), "F2 panel opens")
    p0 = await panel(b)
    check(p0["filter"] == "" and p0["shown"] is None and p0["hint"] is None, "F2a empty filter: no lines", p0["filter"])
    pcts0 = {r["t"][1]: r["t"][3] for r in p0["rows"]}
    fills0 = {s["k"]: s["fill"] for s in p0["slices"]}
    changed = dict(WEIGHTED, very_long_block_name_for_the_narrow_sidebar=9)
    total = sum(changed.values()) + 142
    await set_filter(b, ">5")
    p = await wait_panel(b, lambda q: q["shown"] is not None)
    big = ["b000", "very_long_block_name_for_the_narrow_sidebar", "b001", "b011"]
    check(slice_keys(p) == ["b:" + n for n in big], "F2b >5: only the matching slices, no grey", slice_keys(p))
    check([r["t"][1] for r in p["rows"]] == big + ["o000 (off)"], "F2c list: matching blocks (inactive too)",
          [r["t"][1] for r in p["rows"]])
    check(all(r["t"][3] == pcts0[r["t"][1]] for r in p["rows"]), "F2d list percents equal the unfiltered ones",
          [r["t"] for r in p["rows"]])
    check(all(fills0["b:" + n] == s["fill"] for n, s in zip(big, p["slices"])), "F2e slices keep their colours")
    want_line = "4 of 157 blocks shown · %s of picks" % pct((12 + 9 + 8 + 6) / total)
    check(p["shown"] == want_line, "F2f count line with the summed real percent", [p["shown"], want_line])
    end = await b.js("const s = [...document.querySelectorAll('#pb_weights .pb-w-slice')]; return s[s.length - 1].getAttribute('d');")
    check(end.endswith("100.0000 4.0000 Z"), "F2g the matching slices fill the circle", end)
    focused = await b.js("return document.activeElement === document.querySelector(%s);" % json.dumps(FILTER))
    check(focused, "F2h the filter box keeps the focus while typing")
    await hover_slice(b, "b:b000")
    p = await wait_panel(b, lambda q: "b000" in (q["card"] or ""))
    want = pct(12 / total)
    check(p["card"] == "b000weight 12, " + want, "F2i card percent = the real chance", p["card"])
    aria = await b.js("return document.querySelector('#pb_weights [data-w=\"b:b000\"]').getAttribute('aria-label');")
    check(aria == "b000, weight 12, " + want, "F2j aria label percent = the real chance", aria)
    p = await panel(b)
    check(p["foot"].startswith("3 inactive blocks."), "F2k footer unchanged", p["foot"])

    # F3. "=1": the grey group alone, its card unchanged; no "all equal" line in a mixed category.
    await set_filter(b, "=1")
    p = await wait_panel(b, lambda q: slice_keys(q) == ["grey"])
    tot = pct(142 / total, 1)
    check(slice_keys(p) == ["grey"] and p["rows"] == [] and p["equal"] is None
          and p["shown"] == "142 of 157 blocks shown · %s of picks" % tot, "F3 =1: grey only", p)
    await hover_slice(b, "grey")
    p = await wait_panel(b, lambda q: "142 blocks" in (q["card"] or ""))
    check(p["card"] == "142142 blocks, weight 1,%s each, %s total" % (pct(1 / total), tot), "F3b grey card unchanged",
          p["card"])
    await set_filter(b, ":WEIGHT>=12")
    p = await wait_panel(b, lambda q: slice_keys(q) == ["b:b000"])
    tag = await b.js("return document.querySelector('#pb_weights .pb-w-slice').tagName;")
    check(slice_keys(p) == ["b:b000"] and tag == "circle" and p["shown"] == "1 of 157 blocks shown · %s of picks" % want,
          "F3c prefix form; one match = a full circle", [p["shown"], tag])

    # F4. No match; malformed; HTML-like input.
    await set_filter(b, ">50")
    p = await wait_panel(b, lambda q: (q["shown"] or "").startswith("No block"))
    check(p["shown"] == "No block matches weight >50." and p["slices"] == [] and p["rows"] == [] and p["card"] is None,
          "F4 no match: no pie, the message", p)
    await set_filter(b, ">abc")
    p = await wait_panel(b, lambda q: q["hint"] is not None)
    check(p["hint"] and p["shown"] is None and len(p["slices"]) == 16, "F4b malformed: hint, no filter", p["hint"])
    xss = "<img src=x onerror=window.__xss2=1>"
    await set_filter(b, xss)
    p = await wait_panel(b, lambda q: q["hint"] is not None)
    bad = await b.js("return [typeof window.__xss2, document.querySelectorAll('#pb_weights img[onerror]').length,"
                     "document.querySelector('#pb_weights .pb-w-root').innerHTML.includes('__xss2')];")
    check(p["filter"] == xss and p["hint"] and bad == ["undefined", 0, False], "F4c HTML-like input not interpreted",
          [p["filter"], bad])
    await set_filter(b, "")
    p = await wait_panel(b, lambda q: q["hint"] is None)
    check(p["hint"] is None and p["shown"] is None and len(p["slices"]) == 16, "F4d cleared box: no filter")

    # F5. Kept on category change and data refresh, cleared on close.
    await set_filter(b, ">5")
    await choose(b, "Single")
    p = await wait_panel(b, lambda q: q["cat"] == "Single")
    check(p["filter"] == ">5" and p["shown"] == "No block matches weight >5." and p["slices"] == [],
          "F5 kept on category change", p)
    await choose(b, "Big")
    p = await wait_panel(b, lambda q: q["cat"] == "Big" and len(q["slices"]) == 4)
    check(p["filter"] == ">5" and len(p["slices"]) == 4, "F5b back to Big, still filtered", slice_keys(p))
    with open(DATA_FILE, encoding="utf-8") as fh:
        data = json.load(fh)
    data["blocks"]["b002"]["weight"] = 20
    with open(DATA_FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    await press(b, "#pb_refresh_btn")
    p = await wait_panel(b, lambda q: "b:b002" in slice_keys(q))
    check(p["filter"] == ">5" and slice_keys(p)[0] == "b:b002" and len(p["slices"]) == 5
          and p["shown"].startswith("5 of 157 blocks shown"), "F5c kept on data refresh, new data drawn",
          [slice_keys(p), p["shown"]])
    check(await toggle_panel(b, False), "F5d closing removes everything")
    await toggle_panel(b, True)
    p = await panel(b)
    check(p["filter"] == "" and p["shown"] is None and "grey" in slice_keys(p), "F5e cleared on close", p["filter"])

    # F6. `:weight>N` in the browser search (server rule).
    await set_search(b, ":weight>=20 :on")
    caps = await b.js("return [...document.querySelectorAll('#pb_gallery img')].map(i => i.alt);")
    check(caps == ["b002"], "F6 :weight>=20 in the search box", caps)
    await set_search(b, ":weight>abc")
    caps = await b.js("return [...document.querySelectorAll('#pb_gallery img')].map(i => i.alt);")
    check(caps == [], "F6b malformed term is searched as text (no match, no error)", caps)
    await check_page_errors(b)

    # Screenshots with a filter applied: dark, then light.
    for theme in ("dark", "light"):
        await b.goto(TAB_URL + "?__theme=" + theme, wait_for="#pb_gallery img")
        await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn').title;", 30)
        await idle(b)
        await toggle_panel(b, True)
        await set_filter(b, ">=4")
        await wait_panel(b, lambda q: q["shown"] is not None)
        await hover_slice(b, "b:b000")
        await wait_panel(b, lambda q: "b000" in (q["card"] or ""))
        over = await b.js("const r = document.querySelector('#pb_weights .pb-w-root'); return r.scrollWidth - r.clientWidth;")
        check(over <= 0, "F7 filtered panel fits the sidebar (%s)" % theme, over)
        await shot(b, "weights_filter_%s.png" % theme)
        await set_filter(b, ">abc")
        await wait_panel(b, lambda q: q["hint"] is not None)
        await shot(b, "weights_filter_hint_%s.png" % theme)
    await check_page_errors(b)


async def dark(b):
    """Form category as initial choice, page without horizontal overflow, dark screenshots."""
    await b.goto(TAB_URL + "?__theme=dark", wait_for="#pb_gallery img")
    await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn').title;", 30)
    await idle(b)
    await dropdown_pick(b, "saber")
    await toggle_panel(b, True)
    p = await panel(b)
    check(p["cat"] == "PCharacter", "W13 the form's category is the initial choice", p["cat"])
    await choose(b, "Big")
    await hover_slice(b, "b:b000")
    await wait_panel(b, lambda q: "b000" in (q["card"] or ""))
    await wait_for(b, "const i = document.querySelector('#pb_weights .pb-w-card img'); return !!i && i.complete;", 5)
    over = await b.js("const r = document.querySelector('#pb_weights .pb-w-root'); const w = r.getBoundingClientRect();"
                      "return [r.scrollWidth - r.clientWidth, Math.max(...[...r.querySelectorAll('select, svg, .pb-w-card,"
                      " .pb-w-row, .pb-w-foot')].map(e => e.getBoundingClientRect().right)) - w.right];")
    check(over[0] <= 0 and over[1] <= 0.5, "W14 fits the sidebar width", over)
    await shot(b, "weights_dark.png")
    await click_slice(b, "grey")
    await wait_panel(b, lambda q: q["gridShown"])
    await shot(b, "weights_grid_dark.png")
    await b.click("#pb_weights input[type=checkbox]")
    await hover_slice(b, "b:b100")
    await wait_panel(b, lambda q: "b100" in (q["card"] or ""))
    await wait_for(b, "return false;", 0.4)
    await shot(b, "weights_separate_dark.png")
    await check_page_errors(b)


async def light(b):
    """Light screenshot of the default view (a smaller window: the narrowest sidebar)."""
    await b.cmd("Emulation.setDeviceMetricsOverride", width=1100, height=900, deviceScaleFactor=1, mobile=False)
    await b.goto(TAB_URL + "?__theme=light", wait_for="#pb_gallery img")
    await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn').title;", 30)
    await idle(b)
    await toggle_panel(b, True)
    await hover_slice(b, "grey")
    await wait_panel(b, lambda q: "142 blocks" in (q["card"] or ""))
    over = await b.js("const r = document.querySelector('#pb_weights .pb-w-root'); return r.scrollWidth - r.clientWidth;")
    check(over <= 0, "W15 fits the narrow sidebar", over)
    await shot(b, "weights_light.png")
    await click_slice(b, "grey")
    await wait_panel(b, lambda q: q["gridShown"])
    await shot(b, "weights_grid_light.png")
    await b.click("#pb_weights input[type=checkbox]")
    await hover_slice(b, "b:b100")
    await wait_panel(b, lambda q: "b100" in (q["card"] or ""))
    await wait_for(b, "return false;", 0.4)  # the checkbox's colour transition
    await shot(b, "weights_separate_light.png")
    await check_page_errors(b)


async def look(b):
    await light(b)
    await b.cmd("Emulation.clearDeviceMetricsOverride")
    thumbs = os.path.join(os.path.dirname(DATA_FILE), "thumbs")
    src = os.path.join(thumbs, "rin.webp")
    for i in range(0, 156, 2):
        shutil.copyfile(src, os.path.join(thumbs, "b%03d.webp" % i))
    await dark(b)


if __name__ == "__main__":
    env = {"PB_EXTRA_BLOCKS": json.dumps(_extra())}
    run_part("tab", main, env)
    run_part("tab", look, env)
    run_part("tab", filtered, env)
    finish()
