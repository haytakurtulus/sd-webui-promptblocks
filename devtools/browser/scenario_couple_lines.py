"""Scenario: design notes 54.10 item 2 / 57 in the real management tab - the "⚠ Creates N Forge Couple region
lines" warning under the Text box and per sub-block row under the sub-block rows. The count comes from the server
(POST /promptblocks/couple_lines -> pb_core.couple_hint), the separator from the txt2img Forge Couple widget
(preview_tab.py PB_FAKE_COUPLE puts a minimal stand-in into the other tab). Breaks in block texts follow the
template rule (design notes 57): only the active separator; a block new line breaks only when the separator is a
new line. Follows tile switches, New, typing (debounce) and a changed separator (poll).

Parts: A = Couple separator empty (Couple's default: new line); B = Couple separator "COUPLE" from the start
(block new lines are plain text);
C = no Couple widget on the page (Couple not installed): no request, no warning; D = Couple widget there but the
"Forge Couple integration" setting off (PB_COUPLE_INTEGRATION=0): the route answers with no warning. Exit code 0 =
all passed.
"""
import asyncio
import json
import time

from scenario_lib import check, check_page_errors, finish, idle, load_tab, press, run_part, tile, type_real, wait_for

EXTRA = {
    "pose3": {"category": "PPose", "text": "2girls, hugging\n%PCharacter\n%PCharacter"},
    "outfitted": {"category": "Clothes", "text": "plain",
                  "subs": [{"name": "layered", "text": "jacket\nskirt", "mode": "include", "slot": None}]},
    "couplepose": {"category": "PPose", "text": "a COUPLE b COUPLE c"},
    "mixedpose": {"category": "PPose", "text": "a\nb COUPLE c"},
}

LINES = """const box = id => document.querySelector(id);
const shown = id => { const w = box(id); return !!w && getComputedStyle(w).display !== 'none'
                      && w.getBoundingClientRect().height > 0; };
const lines = id => [...box(id).querySelectorAll('p')].map(p => p.textContent);
return {main: lines('#pb_couple_lines'), subs: lines('#pb_sub_couple_lines'),
        mainShown: shown('#pb_couple_lines_box'), subShown: shown('#pb_sub_couple_lines_box'),
        tags: box('#pb_couple_lines').querySelectorAll('b, i, script, img').length,
        requests: window.__cl || 0};"""

# Counts the page's requests to the route (installed after the page has loaded).
COUNT_REQUESTS = """if (!window.__clWrapped) {
    window.__clWrapped = true; window.__cl = 0;
    const f = window.fetch;
    window.fetch = function (input, init) {
        if (String((input && input.url) || input).includes('/promptblocks/couple_lines')) window.__cl++;
        return f.call(this, input, init);
    };
}
return 1;"""

THREE = "⚠ Creates 3 Forge Couple region lines"
TWO = "⚠ Creates 2 Forge Couple region lines"
SUB_TWO = "⚠ Sub-block layered creates 2 Forge Couple region lines"


def cond(main, subs):
    return ("const t = s => [...document.querySelectorAll(s + ' p')].map(p => p.textContent);"
            "return JSON.stringify([t('#pb_couple_lines'), t('#pb_sub_couple_lines')]) === %s;"
            % json.dumps(json.dumps([main, subs], ensure_ascii=False, separators=(",", ":")), ensure_ascii=False))


async def expect_lines(b, label, main, subs, timeout=10):
    ok = await wait_for(b, cond(main, subs), timeout)
    st = await b.js(LINES)
    check(ok and st["mainShown"] == bool(main) and st["subShown"] == bool(subs), label, st)
    return st


async def set_separator(b, value):
    await b.js("document.querySelector('#forge_couple_t2i .fc_separator input').value = %s; return 1;"
               % json.dumps(value))


async def part_a(b):
    await load_tab(b)
    await b.js(COUNT_REQUESTS)
    await expect_lines(b, "A0 no block loaded: no warning, boxes take no room", [], [])
    await tile(b, "pose3")
    await expect_lines(b, "A1 pose3 (2 block new lines, default separator): 3 lines", [THREE], [])
    await tile(b, "outfitted")
    await expect_lines(b, "A2 outfitted: only the sub-block row warns", [], [SUB_TWO])
    await tile(b, "couplepose")
    await expect_lines(b, "A3 couplepose with the default separator (new line): no warning", [], [])
    # The separator changed in txt2img (the poll notices it while the form is shown).
    await set_separator(b, "COUPLE")
    await expect_lines(b, "A4 separator COUPLE typed in Couple: couplepose now 3 lines", [THREE], [], timeout=6)
    await tile(b, "rin")
    await expect_lines(b, "A5 rin: no warning", [], [])
    await set_separator(b, "SEP")
    await press(b, "#pb_new_btn")
    await expect_lines(b, "A6 New: no warning", [], [])
    await type_real(b, "#pb_text textarea", "x, y SEP z")
    t0 = time.time()
    early = await b.js(LINES)
    st = await expect_lines(b, "A7 typed a literal separator: 2 lines after the debounce", [TWO], [])
    dt = time.time() - t0
    check(not early["main"] and dt >= 0.25, "A7b nothing before the debounce", [early["main"], round(dt, 3)])
    check(st["tags"] == 0, "A7c lines are text only", st)
    await idle(b)
    await press(b, "#pb_reload_btn")
    await expect_lines(b, "A8 Reload of the new form: no warning", [], [])
    await check_page_errors(b)


async def part_b(b):
    await load_tab(b)
    await tile(b, "pose3")
    await expect_lines(b, "B1 separator COUPLE: pose3's new lines are plain text, no warning", [], [])
    await tile(b, "couplepose")
    await expect_lines(b, "B2 separator COUPLE: couplepose 3 lines", [THREE], [])
    await tile(b, "mixedpose")
    await expect_lines(b, "B3 separator COUPLE: mixedpose's new line is plain text, 2 lines", [TWO], [])
    await tile(b, "outfitted")
    await expect_lines(b, "B4 separator COUPLE: no sub-block warning for a block new line", [], [])
    await check_page_errors(b)


async def part_c(b):
    await load_tab(b)
    await b.js(COUNT_REQUESTS)
    await tile(b, "pose3")
    await tile(b, "outfitted")
    await asyncio.sleep(1.5)  # longer than the debounce and one poll
    st = await b.js(LINES)
    check(not st["main"] and not st["subs"] and not st["mainShown"] and not st["subShown"] and st["requests"] == 0,
          "C1 no Couple widget on the page: no request, no warning", st)
    await check_page_errors(b)


async def part_d(b):
    await load_tab(b)
    await b.js(COUNT_REQUESTS)
    await tile(b, "pose3")
    await tile(b, "outfitted")
    await asyncio.sleep(1.5)
    st = await b.js(LINES)
    check(not st["main"] and not st["subs"] and not st["mainShown"] and not st["subShown"] and st["requests"] >= 1,
          "D1 integration setting off: asked, but no warning", st)
    await check_page_errors(b)


if __name__ == "__main__":
    extra = json.dumps(EXTRA)
    run_part("tab", part_a, {"PB_EXTRA_BLOCKS": extra, "PB_FAKE_COUPLE": "-"})
    run_part("tab", part_b, {"PB_EXTRA_BLOCKS": extra, "PB_FAKE_COUPLE": "COUPLE"})
    run_part("tab", part_c, {"PB_EXTRA_BLOCKS": extra})
    run_part("tab", part_d, {"PB_EXTRA_BLOCKS": extra, "PB_FAKE_COUPLE": "-", "PB_COUPLE_INTEGRATION": "0"})
    finish()
