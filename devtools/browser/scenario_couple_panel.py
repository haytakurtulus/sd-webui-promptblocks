"""Scenario: design notes section 56 step 3 in the real management tab - the form's "Forge Couple" panel.

Visibility (owner decision E3, promptblocks_30_tab.js, no Gradio events): the accordion #pb_couple_acc is shown
only while the form's Category is listed in the "Categories with Forge Couple settings" setting (preview_tab.py
PB_COUPLE_CATEGORIES -> GET /promptblocks/blocks "couple_categories"), the loaded block has a stored setting, or
Mode is not Leave. The On-only fields are dimmed while Mode is not On. Values: loaded on every block switch,
saved by Save and by the auto-save of a block switch, kept for a block whose panel is hidden.

Position (owner decision): the panel sits in the block browser column (#pb_browser), right after the Category
filter and before the gallery; its edits still set the Save marker, the browser's search / filter do not.

Parts: A = setting "PPoseCouple"; B = setting empty. Exit code 0 = all passed.
"""
import json

from scenario_lib import (SEARCH, check, check_page_errors, disk, finish, idle, load_tab, pick_in, press, run_part,
                          settle, tile, type_into, wait_for)

ON = {"enable": True, "direction": "vertical", "background": "first", "background_weight": 0.7}
EXTRA = {
    "duo": {"category": "PPoseCouple", "text": "2girls, hugging"},
    "stored": {"category": "PPose", "text": "2girls, back to back", "couple": ON},
}

PANEL = """const acc = document.querySelector('#pb_couple_acc');
const radio = id => { const c = document.querySelector('#' + id + ' input[type="radio"]:checked');
                      return c ? c.value : null; };
const w = document.querySelector('#pb_couple_weight input');
const on = document.querySelector('#pb_couple_on_fields');
return {shown: !!acc && acc.classList.contains('pb-couple-shown') && getComputedStyle(acc).display !== 'none'
               && acc.getBoundingClientRect().height > 0,
        notOn: !!acc && acc.classList.contains('pb-couple-not-on'),
        onOpacity: on ? getComputedStyle(on).opacity : null,
        mode: radio('pb_couple_mode'), direction: radio('pb_couple_direction'),
        background: radio('pb_couple_background'), weight: w ? w.value : null,
        dirty: document.querySelector('#pb_save_btn').classList.contains('pb-dirty')};"""


# DOM order in the block browser column: Category filter -> Forge Couple panel -> gallery.
POSITION = """const acc = document.querySelector('#pb_couple_acc');
const filt = document.querySelector('#pb_cat_filter'), gal = document.querySelector('#pb_gallery');
const after = (x, y) => !!x && !!y && !!(x.compareDocumentPosition(y) & Node.DOCUMENT_POSITION_FOLLOWING);
return {inBrowser: !!acc && !!acc.closest('#pb_browser'), inForm: !!acc && !!acc.closest('#pb_left'),
        afterFilter: after(filt, acc), beforeGallery: after(acc, gal),
        sameParent: !!acc && !!filt && !!gal && acc.parentElement === gal.parentElement};"""

DIRTY = "return document.querySelector('#pb_save_btn').classList.contains('pb-dirty');"


async def pick_filter(b, prefix):
    """Pick the browser's Category filter option whose label (it carries counts) starts with `prefix`."""
    await b.click("#pb_cat_filter input")
    await b.js("const e = document.querySelector('#pb_cat_filter input'); e.select(); return 1;")
    await b.cmd("Input.insertText", text=prefix)
    find = ("const li = [...document.querySelectorAll('#pb_cat_filter ul.options li')]"
            ".map(l => l.innerText.replace(/^\\s*\\u2713/, '').trim()).find(t => t.startsWith(%s));" % json.dumps(prefix))
    assert await wait_for(b, find + "return !!li;", 10), "no filter option %s" % prefix
    label = await b.js(find + "return li;")
    await pick_in(b, "#pb_cat_filter", label)


async def panel(b):
    return await b.js(PANEL)


async def expect_shown(b, label, shown, timeout=5):
    ok = await wait_for(b, "const a = document.querySelector('#pb_couple_acc');"
                           "return !!a && a.classList.contains('pb-couple-shown') === %s;" % json.dumps(shown), timeout)
    st = await panel(b)
    check(ok and st["shown"] == shown, label, st)
    return st


async def open_panel(b):
    if not await b.js("const e = document.querySelector('#pb_couple_mode'); return !!e && e.offsetParent !== null;"):
        await b.js("document.querySelector('#pb_couple_acc .label-wrap').click(); return 1;")
        assert await wait_for(b, "return document.querySelector('#pb_couple_mode').offsetParent !== null;", 10), \
            "Forge Couple accordion did not open"


async def pick_radio(b, root, value):
    """Real click on the radio option `value` of `root` (a Gradio Radio). It sends no event (no listener)."""
    ok = await b.js("const i = document.querySelector('#%s input[type=\"radio\"][value=%s]');"
                    "if (!i) return false; document.querySelectorAll('#pbradio').forEach(e => e.removeAttribute('id'));"
                    "i.closest('label').id = 'pbradio'; return true;" % (root, json.dumps(value)))
    assert ok, "no radio %s in %s" % (value, root)
    await b.click("#pbradio")
    await settle(b)


async def set_weight(b, value):
    await b.click("#pb_couple_weight input")
    await b.js("const e = document.querySelector('#pb_couple_weight input'); e.focus(); e.select(); return 1;")
    await b.cmd("Input.insertText", text=value)
    # Gradio's Number commits its value on blur.
    await b.js("document.querySelector('#pb_couple_weight input').blur(); return 1;")
    await settle(b)


async def part_a(b):
    await load_tab(b)
    pos = await b.js(POSITION)
    check(pos["inBrowser"] and not pos["inForm"] and pos["afterFilter"] and pos["beforeGallery"] and pos["sameParent"],
          "A0 panel in #pb_browser, between the Category filter and the gallery", pos)
    await expect_shown(b, "A1 no block loaded (New form, no category): panel hidden", False)
    await tile(b, "saber")
    st = await expect_shown(b, "A2 saber (PCharacter, not listed, no setting): panel hidden", False)
    check(st["mode"] == "Leave", "A2b hidden fields are loaded (Leave)", st)
    await tile(b, "duo")
    st = await expect_shown(b, "A3 duo (PPoseCouple, listed): panel shown", True)
    check(st["mode"] == "Leave" and st["notOn"], "A3b Leave: On fields dimmed", st)
    await tile(b, "stored")
    st = await expect_shown(b, "A4 stored (PPose not listed, stored setting): panel shown", True)
    check(st["mode"] == "On" and st["direction"] == "Vertical" and st["background"] == "First Line"
          and float(st["weight"]) == 0.7 and not st["notOn"], "A4b stored On setting loaded, not dimmed", st)

    # Value survives an edit + auto-save of a block switch.
    await type_into(b, "#pb_text textarea", ", smiling")
    await tile(b, "saber")
    blocks = disk()["blocks"]
    check(blocks["stored"].get("couple") == ON and blocks["stored"]["text"].endswith(", smiling"),
          "A5 auto-save keeps the stored setting", blocks["stored"])
    # A hidden panel (saber) saves Leave = no key.
    await type_into(b, "#pb_text textarea", ", glowing")
    await press(b, "#pb_save_btn")
    blocks = disk()["blocks"]
    check("couple" not in blocks["saber"] and blocks["saber"]["text"].endswith(", glowing"),
          "A6 hidden panel of saber: Save writes no couple key", blocks["saber"])

    # Mode toggles the dimming; Save writes the panel.
    await tile(b, "duo")
    await open_panel(b)
    st = await panel(b)
    check(st["notOn"] and float(st["onOpacity"]) < 0.9, "A7 Leave: On fields dimmed (opacity)", st)
    await pick_radio(b, "pb_couple_mode", "On")
    ok = await wait_for(b, "return !document.querySelector('#pb_couple_acc').classList.contains('pb-couple-not-on');", 5)
    st = await panel(b)
    check(ok and st["mode"] == "On" and float(st["onOpacity"]) == 1 and st["dirty"],
          "A8 On: not dimmed, Save marker on", st)
    await pick_radio(b, "pb_couple_direction", "Vertical")
    await pick_radio(b, "pb_couple_background", "Last Line")
    await set_weight(b, "0.3")
    await press(b, "#pb_save_btn")
    want = {"enable": True, "direction": "vertical", "background": "last", "background_weight": 0.3}
    blocks = disk()["blocks"]
    check(blocks["duo"].get("couple") == want, "A9 Save writes the On setting", blocks["duo"])
    await pick_radio(b, "pb_couple_mode", "Off")
    ok = await wait_for(b, "return document.querySelector('#pb_couple_acc').classList.contains('pb-couple-not-on');", 5)
    check(ok, "A10 Off: On fields dimmed again", await panel(b))
    # Auto-save through New.
    await press(b, "#pb_new_btn")
    blocks = disk()["blocks"]
    check(blocks["duo"].get("couple") == {"enable": False}, "A11 New auto-saves Off", blocks["duo"])
    st = await expect_shown(b, "A12 New form: hidden again, Leave", False)
    check(st["mode"] == "Leave", "A12b New form fields are Leave", st)
    # The block browser is not the form: search and the Category filter never set the Save marker.
    check(not await b.js(DIRTY), "A12c New form: no Save marker")
    await type_into(b, SEARCH, "duo")
    await pick_filter(b, "PPoseCouple")
    dirty = await b.js(DIRTY)
    # Clear the search again (select all + Backspace, as scenario_browser.set_search).
    await b.click(SEARCH)
    await b.js("const e = document.querySelector(%s); e.focus(); e.select(); return 1;" % json.dumps(SEARCH))
    for t in ("rawKeyDown", "keyUp"):
        await b.cmd("Input.dispatchKeyEvent", type=t, key="Backspace", code="Backspace", windowsVirtualKeyCode=8)
    await settle(b)
    await pick_filter(b, "(all categories)")
    dirty = dirty or await b.js(DIRTY)
    check(not dirty, "A12d search typing / Category filter pick: no Save marker")
    # Category typed on the New form: shown by the JS as soon as the Category is a listed one.
    await pick_in(b, "#pb_category", "PPoseCouple")
    await expect_shown(b, "A13 New form, Category PPoseCouple picked: shown", True)
    await pick_in(b, "#pb_category", "PCharacter")
    await expect_shown(b, "A14 Category PCharacter: hidden", False)

    # A non-Leave Mode is never hidden: duo (Off) moved to a category that is not listed.
    await press(b, "#pb_reload_btn")
    await tile(b, "duo")
    await pick_in(b, "#pb_category", "PCharacter")
    await idle(b)
    await expect_shown(b, "A15 duo (stored Off) with an unlisted Category: still shown", True)
    await press(b, "#pb_reload_btn")
    await check_page_errors(b)


async def part_b(b):
    await load_tab(b)
    await tile(b, "duo")
    await expect_shown(b, "B1 empty setting: duo (no setting) hidden", False)
    await tile(b, "stored")
    await expect_shown(b, "B2 empty setting: stored (has a setting) shown", True)
    await tile(b, "rin")
    await expect_shown(b, "B3 empty setting: rin hidden", False)
    # The stored block's value survives a hidden-panel round trip of another block and a Reload.
    await tile(b, "stored")
    await press(b, "#pb_reload_btn")
    st = await panel(b)
    check(st["mode"] == "On" and st["direction"] == "Vertical", "B4 Reload keeps the loaded setting", st)
    check(disk()["blocks"]["stored"].get("couple") == ON, "B5 nothing written", disk()["blocks"]["stored"])
    await check_page_errors(b)


if __name__ == "__main__":
    extra = json.dumps(EXTRA)
    run_part("tab", part_a, {"PB_EXTRA_BLOCKS": extra, "PB_COUPLE_CATEGORIES": "PPoseCouple"})
    run_part("tab", part_b, {"PB_EXTRA_BLOCKS": extra})
    finish()
