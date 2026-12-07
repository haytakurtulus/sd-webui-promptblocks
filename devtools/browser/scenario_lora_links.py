"""Scenario: design notes section 48 in the real management tab - one Civitai button per LoRA of the form
(LoRA field, Text, sub-block texts, ADetailer texts, in that order): kinds page / search / missing look
different, links open in a new tab (target _blank, rel noopener noreferrer), HTML-like names stay text;
the row follows tile switches, New, and typing (after the 400 ms debounce).

preview_tab.py serves POST /promptblocks/lora_links over a fake LoRA folder in the scratch data
(preview_tab.FAKE_LORAS). Writes lora_links_dark.png / lora_links_light.png into the scratch screenshots
folder. Exit code 0 = all passed.
"""
import base64
import json
import time

import devenv
from scenario_lib import (TAB_URL, check, check_page_errors, finish, idle, load_block, load_tab, press, run_part,
                          tile, type_real, wait_for)

HTML_NAME = "&lt;b&gt;x&lt;/b&gt; \"q\" 'a' & y"
LONG_NAME = "very_long_lora_name_that_goes_on_and_on_v12"
EXTRA = {
    # LoRA field (search: file without info), Text (page via the alias), a sub-block (missing), ADetailer
    # tab 2 (search: broken info), and a repeat of the first name (no second button).
    "inkgirl": {
        "category": "PStyle", "text": "1girl, <lora:InkAlias:0.7>, ink, <lora:plain lora & co #1:0.5>",
        "lora": "<lora:plain lora & co #1:1>",
        "subs": [{"name": "ghost", "text": "<lora:ghost_lora:1>", "mode": "include", "slot": None}],
        "adetailer": ["", "<lora:broken_info:0.4>, face", "", ""],
    },
    "htmlname": {"category": "PStyle", "text": "x", "lora": "<lora:%s:1> <lora:%s:1> <lora:zero_ids:1>"
                 % (HTML_NAME, LONG_NAME)},
}

LINKS = """const box = document.querySelector('#pb_lora_links');
const wrap = document.querySelector('#pb_lora_links_box');
return {shown: !!wrap && getComputedStyle(wrap).display !== 'none' && wrap.getBoundingClientRect().height > 0,
        html: box.innerHTML.length, tags: box.querySelectorAll('b, i, img, script').length,
        items: [...box.children].map(e => { const cs = getComputedStyle(e); return {
          tag: e.tagName, cls: e.className, name: e.dataset.name, label: e.querySelector('.pb-lora-name').textContent,
          mark: e.querySelector('.pb-lora-mark').textContent, title: e.title, href: e.getAttribute('href'),
          target: e.getAttribute('target'), rel: e.getAttribute('rel'), disabled: !!e.disabled,
          border: cs.borderTopStyle, bcolor: cs.borderTopColor, bg: cs.backgroundColor, color: cs.color,
          deco: cs.textDecorationLine}; })};"""


def names_cond(names):
    return ("return JSON.stringify([...document.querySelectorAll('#pb_lora_links > *')].map(e => e.dataset.name))"
            " === %s;" % json.dumps(json.dumps(names, separators=(",", ":"))))


async def links(b, names, timeout=10):
    ok = await wait_for(b, names_cond(names), timeout)
    got = await b.js(LINKS)
    check(ok, "links are %s" % names, [x["name"] for x in got["items"]])
    return got


def kinds(st):
    return [(x["name"], x["cls"].split()[-1]) for x in st["items"]]


async def shot(b, name):
    r = await b.js("const a = document.querySelector('#pb_block_group').getBoundingClientRect();"
                   "return [a.left + scrollX - 8, a.top + scrollY - 8, a.width + 16, a.height + 16];")
    res = await b.cmd("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                      clip={"x": r[0], "y": r[1], "width": r[2], "height": r[3], "scale": 1.5})
    path = devenv.scratch_dir(devenv.SHOT_DIR) / name
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(res["data"]))
    print("screenshot %s" % path, flush=True)


async def main(b):
    await load_tab(b)
    st = await links(b, [])
    check(not st["shown"], "L0 no block loaded: the row takes no room", st)

    # 1. Tile: saber has <lora:saber_v2:0.8> in its LoRA field -> one Civitai page link.
    await tile(b, "saber")
    st = await links(b, ["saber_v2"])
    it = st["items"][0] if st["items"] else {}
    check(st["shown"] and it.get("tag") == "A" and it.get("href") == "https://civitai.com/models/111?modelVersionId=222",
          "L1 saber: page link with model + version id", it)
    check(it.get("target") == "_blank" and it.get("rel") == "noopener noreferrer", "L1b target _blank + rel", it)
    check(it.get("label") == "saber_v2" and it.get("title", "").startswith("saber_v2\n"), "L1c label + tooltip", it)

    # 2. Switch to another block (section 50: a tile; this was the Block dropdown): LoRA field, Text, sub-block,
    #    ADetailer - in that order, repeats once.
    await load_block(b, "inkgirl")
    order = ["plain lora & co #1", "InkAlias", "ghost_lora", "broken_info"]
    st = await links(b, order)
    k = dict(kinds(st))
    check(k == {"plain lora & co #1": "pb-lora-search", "InkAlias": "pb-lora-page", "ghost_lora": "pb-lora-missing",
                "broken_info": "pb-lora-search"}, "L2 kinds per name", kinds(st))
    by = {x["name"]: x for x in st["items"]}
    check(by["plain lora & co #1"]["href"] == "https://civitai.com/search/models?query=plain%20lora%20%26%20co%20%231",
          "L2b search URL encoded (space, &, #)", by["plain lora & co #1"]["href"])
    check(by["InkAlias"]["href"] == "https://civitai.com/models/333?modelVersionId=444",
          "L2c alias resolves to its file's Civitai page", by["InkAlias"]["href"])
    check(by["broken_info"]["href"] == "https://civitai.com/search/models?query=broken_info"
          and "bad JSON" in by["broken_info"]["title"], "L2d broken civitai.info -> search", by["broken_info"])
    g = by["ghost_lora"]
    check(g["tag"] == "BUTTON" and g["disabled"] and g["href"] is None and "LoRA file not found" in g["title"],
          "L2e missing: disabled button, tooltip", g)
    check(all(x["target"] == "_blank" and x["rel"] == "noopener noreferrer" for x in st["items"] if x["tag"] == "A"),
          "L2f every link: target _blank + rel noopener noreferrer", st["items"])
    p, s, m = by["InkAlias"], by["plain lora & co #1"], g
    check(len({(x["border"], x["bcolor"], x["bg"], x["mark"]) for x in (p, s, m)}) == 3
          and p["border"] == "solid" and s["border"] == "dashed" and m["border"] == "dotted"
          and m["deco"] == "line-through",
          "L3 the three kinds render differently", [(x["border"], x["bcolor"], x["bg"], x["mark"], x["deco"])
                                                     for x in (p, s, m)])

    # 3. Tile switch to a block without LoRA: the row is emptied and hidden.
    await tile(b, "rin")
    st = await links(b, [])
    check(not st["shown"], "L4 rin (no LoRA): row hidden", st)

    # 4. Back to saber, then New: cleared.
    await tile(b, "saber")
    await links(b, ["saber_v2"])
    await press(b, "#pb_new_btn")
    st = await links(b, [])
    check(not st["shown"], "L5 New clears the buttons", st)

    # 5. Typing a LoRA tag into Text: nothing before the debounce, the button after it.
    await type_real(b, "#pb_text textarea", "1girl, <lora:saber_v2:1>")
    t0 = time.time()
    early = await b.js("return document.querySelectorAll('#pb_lora_links > *').length;")
    ok = await wait_for(b, names_cond(["saber_v2"]), 10)
    dt = time.time() - t0
    check(early == 0 and ok and dt >= 0.25, "L6 typed tag -> button after the debounce", [early, ok, round(dt, 3)])
    await type_real(b, "#pb_lora input, #pb_lora textarea", "<lora:style_ink:1>")
    st = await links(b, ["style_ink", "saber_v2"])
    check(kinds(st) == [("style_ink", "pb-lora-page"), ("saber_v2", "pb-lora-page")],
          "L6b LoRA field typed: comes first", kinds(st))
    await idle(b)
    # Reload of the unsaved new form blanks it (and lets the next switch through: an invalid modified form
    # refuses a switch, section 26).
    await press(b, "#pb_reload_btn")
    st = await links(b, [])
    check(not st["shown"], "L6c Reload of the new form clears the buttons", st)

    # 6. HTML-like names are text, long names shortened (full name in the tooltip).
    await load_block(b, "htmlname")
    st = await links(b, [HTML_NAME, LONG_NAME, "zero_ids"])
    h = st["items"][0]
    check(h["label"] == HTML_NAME and h["title"].startswith(HTML_NAME + "\n") and st["tags"] == 0
          and h["tag"] == "BUTTON", "L7 HTML-like name shown as text, not interpreted (missing)", h)
    lg = st["items"][1]
    check(lg["label"].endswith("…") and len(lg["label"]) == 32 and lg["title"].startswith(LONG_NAME + "\n"),
          "L7b long name shortened, full name in the tooltip", lg)
    z = st["items"][2]
    check(z["cls"].endswith("pb-lora-search") and z["href"].endswith("query=zero_ids"),
          "L7c civitai.info with id 0 -> search", z)
    await check_page_errors(b)


async def look(b):
    await b.cmd("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
    for theme in ("dark", "light"):
        await b.goto(TAB_URL + "?__theme=" + theme, wait_for="#pb_gallery img")
        await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn').title;", 30)
        await idle(b)
        await load_block(b, "inkgirl")
        await links(b, ["plain lora & co #1", "InkAlias", "ghost_lora", "broken_info"])
        await b.js("document.activeElement && document.activeElement.blur(); return 1;")
        await shot(b, "lora_links_%s.png" % theme)
    await check_page_errors(b)


if __name__ == "__main__":
    env = {"PB_EXTRA_BLOCKS": json.dumps(EXTRA)}
    run_part("tab", main, env)
    run_part("tab", look, env)
    finish()
