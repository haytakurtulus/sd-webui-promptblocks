"""Scenario: design notes section 47 step 3 in the real management tab - the LoRA draft inbox.

First-scan question and both answers; the drafts gallery and the "waiting for info" group; a tile click selects the
LoRA + shows its preview without touching the form; Put into form and Open next (refused while a draft is open, the
step 2 rule); saving a draft removes it from the inbox; Dismiss, Dismiss all shown, Show dismissed + Restore; a LoRA
file added to the fake folder appears after Refresh and after re-opening the tab; the tab button shows " (n)" and
updates (plain label at 0); HTML-like names are not interpreted.

preview_tab.py writes the fake LoRA folder (preview_tab.FAKE_LORAS: saber_v2 is used by the block saber; 5 others
have a .civitai.info, 3 have none) and serves GET /promptblocks/lora_inbox like scripts/promptblocks.py.
Writes lora_inbox_*_{dark,light}.png into the scratch screenshots folder. Exit code 0 = all passed.
"""
import base64
import json
import os
import struct
import urllib.request

import devenv
from scenario_lib import (TAB_URL, F, S, check, check_page_errors, disk, finish, idle, load_tab, press, run_part,
                          settle, tile, wait_for)

LORA_DIR = devenv.PREVIEW_DATA / "loras"
INBOX_FILE = devenv.PREVIEW_DATA / "lora_drafts.json"
HERO = "chars/hero_x.safetensors"
HTML_FILE = "&lt;i&gt;x&lt;i&gt; & 'q'.safetensors"
DRAFTS = ["&lt;i&gt;x&lt;i&gt; & 'q'.safetensors", "broken_info.safetensors", HERO, "style_ink.safetensors",
          "zero_ids.safetensors"]  # same "seen" (one answer) -> path order
NOINFO = ["chars/twin.safetensors", "plain lora & co #1.safetensors", "styles/twin.safetensors"]
DRAFT_REFUSED = "⚠ Unsaved LoRA draft %s: press Save to keep it, or Reload to discard it."

INBOX = """const vis = s => { const e = document.querySelector(s); return !!e && e.offsetParent !== null; };
const tiles = id => [...document.querySelectorAll('#' + id + ' button.thumbnail-item')].map(b => {
    const img = b.querySelector('img'); const cap = b.querySelector('.caption-label');
    return {cap: cap ? cap.textContent.trim() : (img ? img.getAttribute('alt') : ''), title: b.title}; });
const btn = document.querySelector('#tab_promptblocks_tab-button');
const note = document.querySelector('#pb_lora_inbox_note');
return {ask: vis('#pb_lora_inbox_question'),
        question: (document.querySelector('#pb_lora_inbox_question') || {}).innerText || '',
        box: vis('#pb_lora_inbox_note'), askAgain: vis('#pb_lora_ask_again_btn'), note: note ? note.innerText.trim() : '',
        drafts: vis('#pb_lora_inbox_gallery') ? tiles('pb_lora_inbox_gallery') : [],
        noinfo: vis('#pb_lora_noinfo_gallery') ? tiles('pb_lora_noinfo_gallery') : [],
        dismissed: vis('#pb_lora_dismissed_gallery') ? tiles('pb_lora_dismissed_gallery') : [],
        draftsLabel: (document.querySelector('#pb_lora_inbox_gallery label, #pb_lora_inbox_gallery .label') || {}).textContent || '',
        tabBtn: btn ? btn.textContent.replace(/\\s+/g, ' ').trim() : null,
        pick: (document.querySelector('#pb_lora_pick input') || {}).value,
        preview: (document.querySelector('#pb_lora_preview') || {}).innerText || '',
        banner: (() => { const b = document.querySelector('#pb_draft_banner .pb-draft-banner:not(.pb-draft-done)');
                         return b ? b.textContent.trim() : ''; })(),
        tags: document.querySelectorAll('#pb_from_lora i, #pb_from_lora b, #pb_from_lora u').length
              - document.querySelectorAll('#pb_lora_preview i, #pb_lora_preview b').length};"""


async def I(b):
    return await b.js(INBOX)


def route():
    with urllib.request.urlopen(TAB_URL + "promptblocks/lora_inbox", timeout=5) as r:
        return json.load(r)


def stored():
    try:
        with open(INBOX_FILE, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return None


def add_lora(rel, info=None):
    base = os.path.join(str(LORA_DIR), *rel.split("/"))
    os.makedirs(os.path.dirname(base), exist_ok=True)
    header = json.dumps({"w": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}).encode("utf-8")
    with open(base + ".safetensors", "wb") as f:
        f.write(struct.pack("<Q", len(header)) + header + b"\x00\x00")
    if info is not None:
        with open(base + ".civitai.info", "w", encoding="utf-8") as f:
            json.dump(info, f)


async def open_acc(b):
    shown = "const e = document.querySelector('#pb_lora_put_btn'); return !!e && e.offsetParent !== null;"
    if not await b.js(shown):
        await b.click("#pb_from_lora .label-wrap")
        assert await wait_for(b, shown, 30), "Create from LoRA did not open"


async def tab_count_is(b, text, timeout=10):
    return await wait_for(b, "const e = document.querySelector('#tab_promptblocks_tab-button');"
                             "return !!e && e.textContent.replace(/\\s+/g, ' ').trim() === %s;" % json.dumps(text), timeout)


async def inbox_tile(b, gallery, index):
    """Real click on tile `index` of an inbox gallery, then wait until its event has finished."""
    ok = await b.js("const t = document.querySelectorAll('#%s button.thumbnail-item')[%d]; if (!t) return false;"
                    "document.querySelectorAll('#pbitile').forEach(e => e.removeAttribute('id'));"
                    "t.id = 'pbitile'; return true;" % (gallery, index))
    assert ok, "no tile %d in %s" % (index, gallery)
    await press(b, "#pbitile")


async def first_scan_only_new(b):
    await load_tab(b)
    await open_acc(b)
    st = await I(b)
    check(st["ask"] and "8 LoRAs have no block yet" in st["question"] and not st["box"],
          "Q1 first scan: the question instead of the inbox", st)
    check(route() == {"count": 0, "baseline_needed": True} and stored() is None and st["tabBtn"] == "PromptBlocks",
          "Q1b nothing stored before the answer, no count on the tab button", [route(), st["tabBtn"]])
    d0 = disk()
    await press(b, "#pb_lora_inbox_only_new_btn")
    st, s = await I(b), await S(b)
    data = stored() or {}
    check(not st["ask"] and st["box"] and st["drafts"] == [] and st["noinfo"] == [] and "No drafts waiting" in st["note"],
          "Q2 'Only LoRAs added from now on': inbox shown, empty", st)
    check(data.get("baseline_done") is True and len(data.get("entries", {})) == 8
          and {e["state"] for e in data["entries"].values()} == {"ignored"} and "8 LoRAs left out" in (s["status"] or ""),
          "Q2b the 8 LoRAs are stored as ignored", {"stored": data, "status": s["status"]})
    check(disk() == d0, "Q2c blocks.json untouched by the answer")
    check(st["askAgain"], "Q2e 'Ask the first-scan question again' shown while LoRAs are ignored", st["askAgain"])
    await shot(b, "#pb_from_lora", "lora_inbox_ask_again_dark.png")
    check(route()["count"] == 0 and await tab_count_is(b, "PromptBlocks"), "Q2d count 0, plain tab label", route())

    # New files appear after the tab's Refresh: one with info (a draft, counted), one without (waiting for info).
    add_lora("new/fresh_one", {"model": {"name": "Fresh One", "tags": ["style"]}, "trainedWords": ["fresh"]})
    add_lora("new/no_info_yet")
    await press(b, "#pb_refresh_btn")
    st = await I(b)
    check([t["cap"] for t in st["drafts"]] == ["FreshOne"] and [t["cap"] for t in st["noinfo"]] == ["NoInfoYet"],
          "Q3 Refresh: the new LoRA files appear (drafts / waiting for info)", st)
    check(route() == {"count": 1, "baseline_needed": False} and await tab_count_is(b, "PromptBlocks (1)"),
          "Q3b tab button shows (1): waiting-for-info LoRAs are not counted", [route(), (await I(b))["tabBtn"]])
    check(st["drafts"][0]["title"] == "new/fresh_one.safetensors\nKind: style", "Q3c tile tooltip: path + kind",
          st["drafts"])

    # Section 47 step 3b: the "only new" answer can be undone. The question comes back with the 8 ignored LoRAs
    # (the two new files stay waiting and are not asked about); "Add them as drafts" then lists them.
    await press(b, "#pb_lora_ask_again_btn")
    st, s = await I(b), await S(b)
    data = stored() or {}
    check(st["ask"] and "8 LoRAs have no block yet" in st["question"] and not st["box"] and not st["askAgain"],
          "R1 Ask again: the question is back with the right count", st)
    check(data.get("baseline_done") is False and sorted(data.get("entries", {})) == [
              "new/fresh_one.safetensors", "new/no_info_yet.safetensors"]
          and "8 LoRAs no longer left out" in (s["status"] or ""),
          "R1b only the ignored entries are removed, the waiting ones kept", {"stored": data, "status": s["status"]})
    check(route() == {"count": 0, "baseline_needed": True} and await tab_count_is(b, "PromptBlocks"),
          "R1c tab button plain while the question is open", route())
    await press(b, "#pb_lora_inbox_add_all_btn")
    st = await I(b)
    drafts = sorted(t["title"].split("\n")[0] for t in st["drafts"])
    noinfo = sorted(t["title"].split("\n")[0] for t in st["noinfo"])
    check(not st["ask"] and drafts == sorted(DRAFTS + ["new/fresh_one.safetensors"])
          and noinfo == sorted(NOINFO + ["new/no_info_yet.safetensors"]) and not st["askAgain"],
          "R2 'Add them as drafts' after asking again: all drafts listed, link hidden (nothing ignored)", st)
    check(await tab_count_is(b, "PromptBlocks (6)") and route()["count"] == 6, "R2b tab button (6)",
          (await I(b))["tabBtn"])
    await check_page_errors(b)


async def add_all_flow(b):
    await load_tab(b)
    await open_acc(b)
    await press(b, "#pb_lora_inbox_add_all_btn")
    st = await I(b)
    check(not st["ask"] and [t["title"].split("\n")[0] for t in st["drafts"]] == DRAFTS
          and [t["title"].split("\n")[0] for t in st["noinfo"]] == NOINFO,
          "A1 'Add them as drafts': 5 drafts + 3 waiting for info, ordered by path (same date)", st)
    check("5 drafts waiting" in st["note"] and "3 LoRAs waiting for info" in st["note"]
          and await tab_count_is(b, "PromptBlocks (5)") and route()["count"] == 5,
          "A1b note and tab button (5)", [st["note"], route()])
    check(not st["askAgain"], "A1d no 'Ask again' link when nothing is ignored", st["askAgain"])
    html_tile = st["drafts"][0]
    check(html_tile["cap"] == "LtBGtBoldLtBGt" and html_tile["title"] == HTML_FILE + "\nKind: style" and st["tags"] == 0,
          "A1c HTML-like name / path shown as text (caption, tooltip), nothing interpreted", html_tile)

    # Tile click: selects + previews, the form is untouched.
    await tile(b, "saber")
    f0, s0, d0 = await F(b), await S(b), disk()
    await inbox_tile(b, "pb_lora_inbox_gallery", DRAFTS.index(HERO))
    st, f1, s1 = await I(b), await F(b), await S(b)
    check(st["pick"] == HERO and "HeroX" in st["preview"] and "character" in st["preview"],
          "A2 tile click selects the LoRA and shows its preview", {"pick": st["pick"], "preview": st["preview"][:200]})
    check(f1 == f0 and s1["dirty"] is False and s1["epoch"] == s0["epoch"] and disk() == d0 and st["banner"] == "",
          "A2b tile click: form, Save marker and data untouched", {"before": f0, "after": f1})

    # Put into form; Open next is refused while that draft is open (step 2 rule).
    await press(b, "#pb_lora_put_btn")
    f = await F(b)
    check(f["name"] == "HeroX" and (await I(b))["banner"].startswith("⚙ Draft from LoRA " + HERO),
          "A3 Put into form from the selected tile", f["name"])
    d3 = disk()
    await press(b, "#pb_lora_open_next_btn")
    f, st = await F(b), await I(b)
    check(f["name"] == "HeroX" and f["status"] == DRAFT_REFUSED % "HeroX" and disk() == d3 and st["pick"] == HERO,
          "A3b Open next refused while a draft is open (nothing written, pick kept)", {"form": f, "pick": st["pick"]})

    # Save: the block uses the LoRA, so it leaves the inbox; the count follows.
    await press(b, "#pb_save_btn")
    st = await I(b)
    check("HeroX" in disk()["blocks"] and HERO not in [t["title"].split("\n")[0] for t in st["drafts"]]
          and len(st["drafts"]) == 4, "A4 Save of a draft removes it from the inbox", st["drafts"])
    check(await tab_count_is(b, "PromptBlocks (4)") and route()["count"] == 4, "A4b tab button (4) after Save",
          (await I(b))["tabBtn"])

    # Open next: the first waiting draft (the HTML-like one), refused again while it is open; Reload frees it.
    await press(b, "#pb_lora_open_next_btn")
    f, st = await F(b), await I(b)
    check(f["name"] == "LtBGtBoldLtBGt" and st["pick"] == HTML_FILE and "Bold" in st["preview"]
          and st["banner"].startswith("⚙ Draft from LoRA " + HTML_FILE),
          "A5 Open next puts the first waiting draft into the form (dropdown + preview follow)",
          {"name": f["name"], "pick": st["pick"], "banner": st["banner"]})
    await press(b, "#pb_lora_open_next_btn")
    f = await F(b)
    check(f["name"] == "LtBGtBoldLtBGt" and f["status"] == DRAFT_REFUSED % "LtBGtBoldLtBGt",
          "A5b a second Open next is refused", f["status"])
    await press(b, "#pb_reload_btn")

    # Dismiss the selected one (a tile click selects it), then Show dismissed + Restore.
    await inbox_tile(b, "pb_lora_inbox_gallery", 3)  # zero_ids (after HeroX left: html, broken_info, style_ink, zero)
    st = await I(b)
    check(st["pick"] == "zero_ids.safetensors", "A6 tile selects zero_ids", st["pick"])
    await press(b, "#pb_lora_dismiss_btn")
    st, s = await I(b), await S(b)
    check("zero_ids.safetensors" not in [t["title"].split("\n")[0] for t in st["drafts"]] and len(st["drafts"]) == 3
          and "Dismissed" in (s["status"] or "") and (stored() or {})["entries"]["zero_ids.safetensors"]["state"]
          == "dismissed", "A6b Dismiss removes the selected draft", {"drafts": st["drafts"], "status": s["status"]})
    check(await tab_count_is(b, "PromptBlocks (3)"), "A6c tab button (3)", (await I(b))["tabBtn"])
    await b.click("#pb_lora_show_dismissed input")
    await settle(b)
    st = await I(b)
    check([t["title"].split("\n")[0] for t in st["dismissed"]] == ["zero_ids.safetensors"],
          "A7 Show dismissed lists the dismissed draft", st["dismissed"])
    await inbox_tile(b, "pb_lora_dismissed_gallery", 0)
    await press(b, "#pb_lora_restore_btn")
    st = await I(b)
    check("zero_ids.safetensors" in [t["title"].split("\n")[0] for t in st["drafts"]] and st["dismissed"] == []
          and await tab_count_is(b, "PromptBlocks (4)"), "A7b Restore brings it back (count 4)", st)

    # Dismiss all shown: both waiting groups; the tab label is plain again.
    await press(b, "#pb_lora_dismiss_all_btn")
    st = await I(b)
    check(st["drafts"] == [] and st["noinfo"] == [] and len(st["dismissed"]) == 7 and "No drafts waiting" in st["note"],
          "A8 Dismiss all shown empties both groups", st)
    check(await tab_count_is(b, "PromptBlocks") and route()["count"] == 0
          and not (await b.js("return !!document.querySelector('#tab_promptblocks_tab-button .pb-inbox-count');")),
          "A8b count 0: plain tab label", (await I(b))["tabBtn"])
    await b.click("#pb_lora_show_dismissed input")
    await settle(b)

    # A new file: after Refresh it is a draft; another one shows up when the tab is opened again (tab open = scan).
    add_lora("later_a", {"model": {"name": "Later A"}})
    await press(b, "#pb_refresh_btn")
    st = await I(b)
    check([t["cap"] for t in st["drafts"]] == ["LaterA"] and await tab_count_is(b, "PromptBlocks (1)"),
          "A9 a LoRA file added to the folder appears after Refresh", st)
    add_lora("later_b", {"model": {"name": "Later B"}})
    await b.click("#tab_other-button")
    await settle(b)
    check(await tab_count_is(b, "PromptBlocks (1)"), "A10 the count stays on the button while another tab is shown",
          (await I(b))["tabBtn"])
    await b.click("#tab_promptblocks_tab-button")
    ok = await wait_for(b, "return document.querySelectorAll('#pb_lora_inbox_gallery button.thumbnail-item').length"
                           " === 2;", 30)
    await idle(b)
    st = await I(b)
    check(ok and sorted(t["cap"] for t in st["drafts"]) == ["LaterA", "LaterB"] and await tab_count_is(b, "PromptBlocks (2)"),
          "A10b opening the tab scans: the new file appears, the count follows", st)
    await check_page_errors(b)


async def shot(b, selector, name, pad=8):
    r = await b.js("const a = document.querySelector(%s).getBoundingClientRect();"
                   "return [a.left + scrollX - %d, a.top + scrollY - %d, a.width + %d, a.height + %d];"
                   % (json.dumps(selector), pad, pad, 2 * pad, 2 * pad))
    res = await b.cmd("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                      clip={"x": max(0, r[0]), "y": max(0, r[1]), "width": r[2], "height": r[3], "scale": 1.5})
    path = devenv.scratch_dir(devenv.SHOT_DIR) / name
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(res["data"]))
    print("screenshot %s" % path, flush=True)


async def look(b):
    await b.cmd("Emulation.setDeviceMetricsOverride", width=1400, height=1100, deviceScaleFactor=1, mobile=False)
    for theme in ("dark", "light"):
        if INBOX_FILE.exists():
            os.remove(INBOX_FILE)  # the question again (the page then shows it after ↻)
        await b.goto(TAB_URL + "?__theme=" + theme, wait_for="#pb_gallery img")
        await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn').title;", 30)
        await idle(b)
        await open_acc(b)
        await press(b, "#pb_lora_refresh_btn")
        await b.js("window.scrollTo(0, 0); return 1;")
        await shot(b, "#pb_from_lora", "lora_inbox_question_%s.png" % theme)
        await press(b, "#pb_lora_inbox_add_all_btn")
        await tab_count_is(b, "PromptBlocks (5)")
        await b.js("document.activeElement && document.activeElement.blur(); return 1;")
        await shot(b, "#pb_from_lora", "lora_inbox_gallery_%s.png" % theme)
        await b.js("window.scrollTo(0, 0); return 1;")
        await shot(b, "#tab_promptblocks_tab-button", "lora_inbox_tab_button_%s.png" % theme, pad=12)
    await check_page_errors(b)


if __name__ == "__main__":
    run_part("tab", first_scan_only_new)
    run_part("tab", add_all_flow)
    run_part("tab", look)
    finish()
