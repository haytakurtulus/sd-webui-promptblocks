"""Scenario: design notes section 47 step 2 in the real management tab - "Create from LoRA".

The LoRA list shows the used marks; picking a LoRA shows its preview and leaves the form alone; "Put into form"
is a block switch like New (a modified valid form is auto-saved first, an invalid one refuses and keeps both
the form and the LoRA choice) and fills every field + the thumbnail; while the unsaved draft is in the form every
switch away (tile, New, a second Put) is refused (user decision), and the banner stays until the form is
saved (block saved with its thumbnail; a failed Save keeps the draft) or Reload discards it; the Civitai buttons (section 48)
appear for the drafted LoRA; HTML-like file names stay text.

preview_tab.py writes the fake LoRA folder (preview_tab.FAKE_LORAS) and hands it to the tab through
ui.set_lora_source, like scripts/promptblocks.py does with Forge's folder. Writes from_lora_*_{dark,light}.png
into the scratch screenshots folder. Exit code 0 = all passed.
"""
import base64
import json
import os

import devenv
from scenario_lib import (TAB_URL, F, S, check, check_page_errors, ctrl_s, disk, editing, finish, idle, load_tab,
                          pick_in, press, run_part, settle, tile, type_into, wait_for)

TEXT = "#pb_text textarea"
NAME = "#pb_name textarea, #pb_name input"
HERO = "chars/hero_x.safetensors"
HTML_STEM = "&lt;i&gt;x&lt;i&gt; & 'q'"  # no "/": a path separator
HTML_FILE = HTML_STEM + ".safetensors"
THUMB_DIR = devenv.PREVIEW_DATA / "thumbs"
EXTRA = {
    # Uses style_ink only through its alias -> "(used via alias)".
    "inkuser": {"category": "PStyle", "text": "ink, <lora:InkAlias:0.6>"},
}

OPTIONS = """const lis = [...document.querySelectorAll('#pb_lora_pick ul.options li')];
return {labels: lis.map(l => l.innerText.replace(/^\\s*\\u2713/, '').trim()),
        tags: document.querySelectorAll('#pb_lora_pick ul.options li i, #pb_lora_pick ul.options li b').length};"""

PANEL = """const pv = document.querySelector('#pb_lora_preview');
const box = document.querySelector('#pb_draft_banner');
const ban = box ? box.querySelector('.pb-draft-banner') : null;
const shown = !!box && getComputedStyle(box).display !== 'none' && box.getBoundingClientRect().height > 0;
const thumb = document.querySelector('#pb_thumb img');
const v = s => { const e = document.querySelector(s); return e ? e.value : null; };
return {preview: pv ? pv.innerText.trim() : null, previewImg: pv ? !!pv.querySelector('img.pb-lp-image') : false,
        previewTags: pv ? pv.querySelectorAll('.pb-lora-preview i:not(.x), u, script').length : -1,
        previewPre: pv && pv.querySelector('pre') ? pv.querySelector('pre').textContent : null,
        banner: shown ? ban.textContent.trim() : '', bannerTags: box ? box.querySelectorAll('i, b, u').length : -1,
        pick: v('#pb_lora_pick input'), thumb: !!(thumb && thumb.getAttribute('src')),
        weight: v('#pb_weight input'), active: document.querySelector('#pb_active input').checked,
        slot: v('#pb_block_slot input'), bans: v('#pb_bans textarea, #pb_bans input'),
        ad: [1, 2, 3, 4].map(i => v('#pb_ad_text_' + i + ' textarea')),
        links: [...document.querySelectorAll('#pb_lora_links > *')].map(e => ({name: e.dataset.name,
          cls: e.className, href: e.getAttribute('href')})),
        linkTags: document.querySelectorAll('#pb_lora_links i, #pb_lora_links b, #pb_lora_links u').length};"""


async def P(b):
    return await b.js(PANEL)


async def open_acc(b):
    shown = "const e = document.querySelector('#pb_lora_put_btn'); return !!e && e.offsetParent !== null;"
    if not await b.js(shown):
        await b.click("#pb_from_lora .label-wrap")
        assert await wait_for(b, shown, 30), "Create from LoRA did not open"


async def options(b):
    await b.click("#pb_lora_pick input")
    await wait_for(b, "return document.querySelectorAll('#pb_lora_pick ul.options li').length > 0;", 10)
    got = await b.js(OPTIONS)
    await b.js("document.activeElement && document.activeElement.blur(); return 1;")
    await settle(b)
    return got


async def pick_lora(b, label):
    await pick_in(b, "#pb_lora_pick", label)


async def put(b):
    await press(b, "#pb_lora_put_btn")


# Status of a refused switch while an unsaved draft is in the form (innerText: the backticks are rendered as code).
DRAFT_REFUSED = "⚠ Unsaved LoRA draft %s: press Save to keep it, or Reload to discard it."


async def clear_field(b, selector):
    """Real keys: click, select the whole value, Backspace; then wait until idle (as scenario_autosave)."""
    await b.click(selector)
    await b.js("const e = document.querySelector(%s); e.focus(); e.select(); return 1;" % json.dumps(selector))
    for t in ("rawKeyDown", "keyUp"):
        await b.cmd("Input.dispatchKeyEvent", type=t, key="Backspace", code="Backspace", windowsVirtualKeyCode=8)
    await settle(b)


def banner_for(rel):
    return "⚙ Draft from LoRA %s — auto-generated, not reviewed yet. Check it and press Save." % rel


async def main(b):
    await load_tab(b)
    await open_acc(b)

    # 1. The list: relative paths, used marks; nothing interpreted as HTML.
    got = await options(b)
    labels = got["labels"]
    want = ["chars/hero_x.safetensors", "chars/twin.safetensors (same name twice)", "saber_v2.safetensors (used)",
            "style_ink.safetensors (used via alias)", "styles/twin.safetensors (same name twice)",
            HTML_FILE, "plain lora & co #1.safetensors"]
    check(all(w in labels for w in want) and got["tags"] == 0, "F1 list shows the used marks, HTML-like name as text",
          labels)
    check(labels == sorted(labels, key=lambda s: (s.split(" (")[0].lower())), "F1b sorted by path", labels)

    # 2. Selecting shows the preview and changes nothing in the form (a loaded block, nothing written).
    await tile(b, "saber")
    form0, sw0, d0 = await F(b), await S(b), disk()
    await pick_lora(b, HERO)
    ok = await wait_for(b, "return (document.querySelector('#pb_lora_preview').innerText || '').includes('HeroX');", 10)
    pn = await P(b)
    check(ok and "character" in pn["preview"] and "Civitai tags: character" in pn["preview"] and pn["previewImg"]
          and pn["previewPre"] == "hero x, red hair,\nschool uniform", "F2 select: preview with kind, draft, image", pn)
    form1, sw1, d1 = await F(b), await S(b), disk()
    check(form1 == form0 and sw1["dirty"] is False and sw1["epoch"] == sw0["epoch"] and d1 == d0 and pn["banner"] == "",
          "F2b select: form, Save marker and data untouched", {"before": form0, "after": form1})

    # 3. Put with a modified valid form: that block is auto-saved first, then the form holds the draft.
    await type_into(b, TEXT, ", EDIT_FL")
    await put(b)
    d2 = disk()
    check(d2["blocks"]["saber"]["text"].endswith(", EDIT_FL") and len(d2["backups"] - d1["backups"]) == 1,
          "F3 modified saber auto-saved before the draft (one backup)", d2["blocks"]["saber"]["text"])
    f, sw, pn = await F(b), await S(b), await P(b)
    check(f["name"] == "HeroX" and f["category"] == "PCharacter" and f["text"] == "hero x, red hair,\nschool uniform"
          and f["lora"] == "<lora:hero_x:0.7>" and f["subs"] == [""] * len(f["subs"]) and f["loaded"] == ""
          and f["editing"] == editing(None),
          "F3b Put fills Name / Category / Text / LoRA, no sub-blocks, no loaded block (as after New)", f)
    check(pn["thumb"] and pn["weight"] == "1" and pn["active"] is True and not pn["slot"] and not pn["bans"]
          and pn["ad"] == ["", "", "", ""], "F3c thumbnail from the preview; weight 1, active, no slot / bans / AD", pn)
    check(pn["banner"] == banner_for(HERO) and sw["dirty"] is True and "Saved saber" in (sw["status"] or ""),
          "F3d banner shown, Save marker on, status names the auto-save", {"banner": pn["banner"], "sw": sw})
    check("HeroX" not in d2["blocks"], "F3e the draft itself is not saved", sorted(d2["blocks"]))
    ok = await wait_for(b, "return [...document.querySelectorAll('#pb_lora_links > *')].map(e => e.dataset.name)"
                           ".join('|') === 'hero_x';", 10)
    pn = await P(b)
    check(ok and pn["links"] and pn["links"][0]["href"] == "https://civitai.com/models/555?modelVersionId=666",
          "F3f Civitai button for the drafted LoRA", pn["links"])

    # 4. Save: the block is saved with its thumbnail; the banner goes away; the list's ↻ marks it used.
    await press(b, "#pb_save_btn")
    d3, pn, sw = disk(), await P(b), await S(b)
    hero = d3["blocks"].get("HeroX") or {}
    check(hero.get("lora") == "<lora:hero_x:0.7>" and hero.get("category") == "PCharacter"
          and os.path.isfile(THUMB_DIR / "HeroX.webp"), "F4 Save writes the block and its thumbnail", hero)
    check(pn["banner"] == "" and sw["dirty"] is False, "F4b banner gone after Save", pn["banner"])
    check(sw["loaded"] == "HeroX" and sw["editing"] == editing("HeroX"), "F4f the saved draft is the loaded block",
          [sw["loaded"], sw["editing"]])
    try:
        from PIL import Image
        with Image.open(THUMB_DIR / "HeroX.webp") as im:
            px = im.convert("RGB").getpixel((im.width // 2, im.height // 2))
            size = im.size
    except Exception as e:  # no file: F4 failed already
        px, size = repr(e), None
    check(isinstance(px, tuple) and all(abs(a - b) < 12 for a, b in zip(px, (40, 170, 90))) and max(size) == 128,
          "F4e the saved thumbnail is the LoRA preview (normal 128 px thumbnail)", [px, size])
    await press(b, "#pb_lora_refresh_btn")
    got = await options(b)
    check("chars/hero_x.safetensors (used)" in got["labels"], "F4c ↻ refreshes the used marks", got["labels"])
    pn = await P(b)
    check((pn["pick"] or "").startswith(HERO) and "HeroX" in pn["preview"], "F4d ↻ keeps the listed choice and its preview", pn["pick"])

    # 5. User decision: while an unsaved draft is in the form, every switch away is refused (tile, another tile,
    #    New, a second Put): nothing written, form + banner kept, status says what to do.
    await put(b)
    pn, f = await P(b), await F(b)
    check(f["name"] == "HeroX_2" and pn["banner"] == banner_for(HERO), "F5 Put on a saved form: unique name, banner",
          f["name"])
    d5 = disk()
    refused = DRAFT_REFUSED % "HeroX_2"

    async def still_draft(label):
        f, pn = await F(b), await P(b)
        check(f["name"] == "HeroX_2" and f["text"] == "hero x, red hair,\nschool uniform" and f["status"] == refused
              and pn["banner"] == banner_for(HERO) and f["loaded"] == "" and disk() == d5,
              label + ": refused, nothing written, form + banner kept", {"form": f, "banner": pn["banner"]})

    await tile(b, "rin")
    await still_draft("F5a draft + tile click")
    await tile(b, "saber")  # section 50: was the Block dropdown
    await still_draft("F5b draft + another tile")
    await press(b, "#pb_new_btn")
    await still_draft("F5c draft + New")
    await put(b)
    await still_draft("F5d draft + second Put")
    # Reload discards the draft and ends the draft state: a tile click works again.
    await press(b, "#pb_reload_btn")
    await tile(b, "rin")
    f, pn = await F(b), await P(b)
    check(f["name"] == "rin" and pn["banner"] == "" and "HeroX_2" not in disk()["blocks"],
          "F5e Reload discards the draft; then a tile click loads", f["name"])
    # Save (Ctrl+S) keeps it and ends the draft state: a tile click works.
    await put(b)
    await ctrl_s(b)
    d = disk()
    await tile(b, "rin")
    f, pn = await F(b), await P(b)
    check("HeroX_2" in d["blocks"] and f["name"] == "rin" and pn["banner"] == "",
          "F5f Ctrl+S saves the draft; then a tile click loads", {"name": f["name"], "saved": sorted(d["blocks"])})
    # A normal (non-draft) modified form is still auto-saved on a switch (section 26).
    await type_into(b, TEXT, ", EDIT_RIN")
    d = disk()
    await tile(b, "saber")
    d2, f = disk(), await F(b)
    check(d2["blocks"]["rin"]["text"].endswith(", EDIT_RIN") and len(d2["backups"] - d["backups"]) == 1
          and f["name"] == "saber", "F5g non-draft modified form: auto-saved on a switch as before", f["name"])

    # 6. Invalid modified form: Put refuses, keeps the form and the LoRA choice; nothing written.
    await press(b, "#pb_new_btn")
    await type_into(b, NAME, "onlyname")
    await pick_lora(b, HTML_FILE)
    ok = await wait_for(b, "return (document.querySelector('#pb_lora_preview').innerText || '').includes('Bold');", 10)
    pn = await P(b)
    check(ok and HTML_FILE in pn["preview"] and "&lt;b&gt;" not in pn["preview"] and pn["previewTags"] == 0
          and "&lt;u&gt;ink&lt;/u&gt;" in (pn["previewPre"] or ""), "F6 HTML-like preview shown as text", pn["preview"])
    d6 = disk()
    await put(b)
    f, pn = await F(b), await P(b)
    check(f["name"] == "onlyname" and "Category" in (f["status"] or "") and pn["banner"] == ""
          and pn["pick"] == HTML_FILE and HTML_FILE in pn["preview"], "F6b invalid form: Put refused, both kept",
          {"form": f, "pick": pn["pick"]})
    check(disk() == d6, "F6c nothing written by the refused Put")

    # 7. Reload (blank), Put the HTML-like LoRA: banner / text / buttons show the name as text.
    await press(b, "#pb_reload_btn")
    await put(b)
    f, pn = await F(b), await P(b)
    check(pn["banner"] == banner_for(HTML_FILE) and pn["bannerTags"] == 0, "F7 HTML-like file name in the banner as text",
          pn["banner"])
    check(f["text"] == "&lt;u&gt;ink&lt;/u&gt;" and f["lora"] == "<lora:%s:1>" % HTML_STEM and f["category"] == "PStyle",
          "F7b HTML-like draft fields are plain text", f)
    ok = await wait_for(b, "return [...document.querySelectorAll('#pb_lora_links > *')].map(e => e.dataset.name)"
                           ".join('|') === %s;" % json.dumps(HTML_STEM), 10)
    pn = await P(b)
    check(ok and pn["linkTags"] == 0 and pn["links"][0]["cls"].endswith("pb-lora-search"),
          "F7c Civitai button for the HTML-like LoRA, not interpreted", pn["links"])

    # 7b. A failed Save keeps the draft state: Text emptied -> Save refused -> a tile click is still refused.
    await clear_field(b, TEXT)
    await press(b, "#pb_save_btn")
    f = await F(b)
    check("Text" in (f["status"] or "") and "LtBGtBoldLtBGt" not in disk()["blocks"], "F7d invalid draft: Save refused",
          f["status"])
    await tile(b, "rin")
    f, pn = await F(b), await P(b)
    check(f["name"] == "LtBGtBoldLtBGt" and f["status"] == DRAFT_REFUSED % "LtBGtBoldLtBGt"
          and pn["banner"] == banner_for(HTML_FILE), "F7e after a failed Save the draft still refuses a switch", f)

    # 8. Reload replaces the draft form: banner gone, blank form.
    await press(b, "#pb_reload_btn")
    f, pn = await F(b), await P(b)
    check(pn["banner"] == "" and f["name"] == "" and not pn["thumb"], "F8 Reload: banner gone, blank form", f)

    # 9. The tab's Refresh (↻ in the action bar) also rebuilds the LoRA list: a new file appears, the choice stays.
    with open(devenv.PREVIEW_DATA / "loras" / "zz_new_file.safetensors", "wb") as fh:
        fh.write(b"\x00" * 8)  # list_loras opens no file: any content will do
    await press(b, "#pb_refresh_btn")
    got = await options(b)
    pn = await P(b)
    check("zz_new_file.safetensors" in got["labels"] and pn["pick"] == HTML_FILE,
          "F9 tab Refresh lists a new LoRA file and keeps the choice", {"labels": got["labels"], "pick": pn["pick"]})
    await check_page_errors(b)


async def shot(b, selector, name, pad=8):
    r = await b.js("const a = document.querySelector(%s).getBoundingClientRect();"
                   "return [a.left + scrollX - %d, a.top + scrollY - %d, a.width + %d, a.height + %d];"
                   % (json.dumps(selector), pad, pad, 2 * pad, 2 * pad))
    res = await b.cmd("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                      clip={"x": r[0], "y": r[1], "width": r[2], "height": r[3], "scale": 1.5})
    path = devenv.scratch_dir(devenv.SHOT_DIR) / name
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(res["data"]))
    print("screenshot %s" % path, flush=True)


async def look(b):
    await b.cmd("Emulation.setDeviceMetricsOverride", width=1400, height=1100, deviceScaleFactor=1, mobile=False)
    for theme in ("dark", "light"):
        await b.goto(TAB_URL + "?__theme=" + theme, wait_for="#pb_gallery img")
        await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn').title;", 30)
        await idle(b)
        await open_acc(b)
        await pick_lora(b, HERO)
        await wait_for(b, "return (document.querySelector('#pb_lora_preview').innerText || '').includes('HeroX');", 10)
        await b.js("document.activeElement && document.activeElement.blur(); return 1;")
        await shot(b, "#pb_right", "from_lora_accordion_%s.png" % theme)
        await put(b)
        await wait_for(b, "return [...document.querySelectorAll('#pb_lora_links > *')].length > 0;", 10)
        await b.js("document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); return 1;")
        await shot(b, "#pb_main", "from_lora_form_%s.png" % theme)
        await press(b, "#pb_reload_btn")
    await check_page_errors(b)


if __name__ == "__main__":
    env = {"PB_EXTRA_BLOCKS": json.dumps(EXTRA)}
    run_part("tab", main, env)
    run_part("tab", look, env)
    finish()
