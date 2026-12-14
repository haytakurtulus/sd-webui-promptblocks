"""Scenario: design notes section 55 - coexistence with Booru Tag Autocomplete ("TAC") and tag completion
in the management tab.

TAC itself is NOT loaded (never run anything from that extension): the page gets a fake of its two relevant
parts on a field: a `div.autocompleteParent` as the field's next sibling with inline `display: flex` (TAC's
"list visible" state) and a bubble-phase `keydown` listener on the same field that records the keys.

Part "tab" (management tab preview):
  b2: the Text box, the 6 sub-block text boxes and the LoRA box carry class "prompt"; each field is checked
      against TAC's core selector `.prompt > label > textarea` and its actual DOM path is printed.
  a1-a3 on #pb_text and #pb_sub_text_0: with our popup open, ArrowUp / ArrowDown / Tab / Enter / Escape never
      reach the fake listener; the field has class pb-popup-open while open; the fake list is hidden while ours
      is open (inline display none + the style.css rule against a later display: flex) and stays display: none
      after accept / Escape / blur / no candidates; with our popup closed the keys do reach it.
Part "harness" (fake WebUI page): the same on the txt2img prompt box, the class moving to another field when
  the popup switches fields, and a field without a fake list (TAC not installed) showing no error.

Starts preview_tab.py / harness_server.py and a headless browser itself (all stopped at the end).
Exit code 0 = all passed.
"""
import asyncio
import json

from scenario_lib import (check, check_page_errors, finish, harness_load, idle, key, load_tab, run_part, set_prompt,
                          settle, tile, type_real, wait_for)

EXTRA = {
    "happy": {"category": "PEmotion", "text": "smile, happy"},
}

OPEN = "return document.querySelector('.pb-popup').style.display === 'block';"
NAMES = "return [...document.querySelectorAll('.pb-popup .pb-item .pb-name')].map(e => e.textContent);"
TAC_SEL = ".prompt > label > textarea"

# Installs the fake TAC on field `sel` (once): list div as next sibling + recording keydown (bubble) listener.
INSTALL = """const el = document.querySelector(%s);
if (!el.__fakeTac) {
    const div = document.createElement('div');
    div.className = 'autocompleteParent fakeTac';
    div.textContent = 'fake TAC list';
    div.style.display = 'flex';
    el.parentNode.insertBefore(div, el.nextSibling);
    el.__fakeTac = {keys: [], div};
    el.addEventListener('keydown', e => el.__fakeTac.keys.push(e.key));
}
return 1;"""

# State of the fake TAC and our marker class on field `sel`.
STATE = """const el = document.querySelector(%s);
const f = el.__fakeTac;
return {keys: f ? f.keys.slice() : null, inline: f ? f.div.style.display : null,
        computed: f ? getComputedStyle(f.div).display : null,
        marked: el.classList.contains('pb-popup-open'),
        open: document.querySelector('.pb-popup').style.display === 'block', value: el.value};"""

# TAC shows its list: inline display flex (as its showResults() does), keys reset.
TAC_SHOW = "const f = document.querySelector(%s).__fakeTac; f.div.style.display = 'flex'; return 1;"
RESET_KEYS = "document.querySelector(%s).__fakeTac.keys.length = 0; return 1;"


async def press(b, k):
    """Real key press (Tab is not in scenario_lib.KEYS)."""
    codes = {"Tab": 9, "Enter": 13, "Escape": 27, "ArrowUp": 38, "ArrowDown": 40}
    for t in ("rawKeyDown", "keyUp"):
        await b.cmd("Input.dispatchKeyEvent", type=t, key=k, code=k, windowsVirtualKeyCode=codes[k])


async def st(b, sel):
    return await b.js(STATE % json.dumps(sel))


async def wait_open(b, timeout=5):
    return await wait_for(b, OPEN, timeout)


async def calm(b, tab):
    """Let the page settle (tab: also wait for Gradio events of the edits)."""
    await asyncio.sleep(0.15)
    if tab:
        await settle(b)


async def tac_checks(b, sel, label, tab):
    """a1-a3 on one field. `label` prefixes every check line."""
    q = json.dumps(sel)
    await b.js("document.querySelector(%s).scrollIntoView({block: 'center'}); return 1;" % q)
    await b.js(INSTALL % q)
    s = await st(b, sel)
    check(s["inline"] == "flex" and s["computed"] == "flex" and not s["marked"],
          "%s 0 fake TAC list visible, field not marked, before our popup opens" % label, s)

    # Open: class on, TAC list hidden (inline none) and kept hidden by CSS when TAC shows it again later.
    await type_real(b, sel, ", ~sa")
    ok = await wait_open(b)
    s = await st(b, sel)
    check(ok and s["marked"] and s["inline"] == "none" and s["computed"] == "none",
          "%s 1 popup open: field has pb-popup-open, fake list display none" % label, s)
    await b.js(TAC_SHOW % q)
    s = await st(b, sel)
    check(s["inline"] == "flex" and s["computed"] == "none",
          "%s 2 a later display: flex from TAC stays hidden by the style.css rule" % label, s)

    # Arrows + Tab (accept) never reach the fake listener; Tab accepted our item.
    await b.js(RESET_KEYS % q)
    await press(b, "ArrowDown")
    await press(b, "ArrowUp")
    await press(b, "Tab")
    await calm(b, tab)
    s = await st(b, sel)
    check(s["keys"] == [], "%s 3 ArrowDown / ArrowUp / Tab handled by our popup never reach TAC" % label, s)
    check(s["value"].endswith(", ~saber") and not s["open"] and not s["marked"] and s["inline"] == "none"
          and s["computed"] == "none",
          "%s 4 Tab accepted ~saber: popup closed, class removed, fake list display none" % label, s)
    focused = await b.js("return document.activeElement === document.querySelector(%s);" % q)
    check(focused, "%s 5 Tab with our popup open did not move the focus" % label)

    # Enter (accept).
    await type_real(b, sel, ", ~sa")
    ok = await wait_open(b)
    await b.js(TAC_SHOW % q)
    await b.js(RESET_KEYS % q)
    await press(b, "Enter")
    await calm(b, tab)
    s = await st(b, sel)
    check(ok and s["keys"] == [] and s["value"].endswith(", ~saber, ~saber") and not s["open"] and not s["marked"]
          and s["inline"] == "none", "%s 6 Enter accepted, never reached TAC; fake list display none" % label, s)

    # Escape.
    await type_real(b, sel, ", %P")
    ok = await wait_open(b)
    await b.js(TAC_SHOW % q)
    await b.js(RESET_KEYS % q)
    await press(b, "Escape")
    await calm(b, tab)
    s = await st(b, sel)
    check(ok and s["keys"] == [] and s["value"].endswith(", %P") and not s["open"] and not s["marked"]
          and s["inline"] == "none", "%s 7 Escape closed ours, never reached TAC; fake list display none" % label, s)

    # No candidates: typing on until nothing matches closes the popup (and the TAC list).
    await type_real(b, sel, " ~sa")
    ok = await wait_open(b)
    await b.js(TAC_SHOW % q)
    # No click (a click at the field's centre could land on our popup's item and accept it): keep typing.
    await b.cmd("Input.insertText", text="zzqx")
    await calm(b, tab)
    s = await st(b, sel)
    check(ok and s["value"].endswith(" ~sazzqx") and not s["open"] and not s["marked"] and s["inline"] == "none",
          "%s 8 no candidates closed ours: class removed, fake list display none" % label, s)

    # Blur.
    await type_real(b, sel, " ~sa")
    ok = await wait_open(b)
    await b.js(TAC_SHOW % q)
    await b.js("document.querySelector(%s).blur(); return 1;" % q)
    await calm(b, tab)
    s = await st(b, sel)
    check(ok and not s["open"] and not s["marked"] and s["inline"] == "none",
          "%s 9 blur closed ours: class removed, fake list display none" % label, s)

    # Our popup closed: TAC gets every key (Tab last: it moves the focus away).
    await b.click(sel)
    await b.js("const e = document.querySelector(%s); e.selectionStart = e.selectionEnd = e.value.length;"
               "return 1;" % q)
    await calm(b, tab)
    await b.js(TAC_SHOW % q)
    await b.js(RESET_KEYS % q)
    s0 = await st(b, sel)
    for k in ("ArrowDown", "ArrowUp", "Enter", "Escape", "Tab"):
        await press(b, k)
    await calm(b, tab)
    s = await st(b, sel)
    check(not s0["open"] and s["keys"] == ["ArrowDown", "ArrowUp", "Enter", "Escape", "Tab"],
          "%s 10 with our popup closed every key reaches TAC" % label, s)
    check(s["inline"] == "flex" and s["computed"] == "flex",
          "%s 11 with our popup closed the TAC list is left alone" % label, s)


async def part_tab(b):
    await load_tab(b)
    await tile(b, "saber")

    # b1 / b2: who has class "prompt", and does each field match TAC's core selector?
    info = await b.js("""
        const path = el => { const out = []; let e = el;
            for (let i = 0; e && i < 4; i++, e = e.parentElement) {
                out.unshift(e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
                            [...e.classList].filter(c => !c.startsWith('svelte-')).map(c => '.' + c).join(''));
            }
            return out.join(' > '); };
        const ids = ['pb_text', 'pb_lora'].concat([0, 1, 2, 3, 4, 5].map(i => 'pb_sub_text_' + i));
        const rows = ids.map(id => { const w = document.getElementById(id);
            const f = w ? w.querySelector('textarea, input') : null;
            return {id, wrapPrompt: !!w && w.classList.contains('prompt'), tag: f ? f.tagName : null,
                    matches: !!f && f.matches(%s), path: f ? path(f) : null}; });
        const promptIds = [...document.querySelectorAll('.prompt')].map(e => e.id || e.tagName);
        return {rows, promptIds};""" % json.dumps(TAC_SEL))
    for r in info["rows"]:
        print("DOM %-14s %s" % (r["id"], r["path"]), flush=True)
    expected = sorted(r["id"] for r in info["rows"] if r["id"] != "pb_lora")
    check(sorted(info["promptIds"]) == expected, "B1 exactly the Text and 6 sub text boxes have class prompt",
          info["promptIds"])
    for r in info["rows"]:
        if r["id"] == "pb_lora":
            # Section 55 b (user decision 2026-12-15): the one-line LoRA box is an <input> that TAC's core
            # selector never reaches, so it does not get class prompt.
            check(not r["wrapPrompt"] and r["tag"] == "INPUT" and not r["matches"],
                  "B3 pb_lora has no class prompt and stays an <input>", r)
            continue
        check(r["wrapPrompt"] and r["matches"], "B2 %s matches TAC's core selector %s" % (r["id"], TAC_SEL), r)

    await tac_checks(b, "#pb_text textarea", "T", tab=True)
    await tac_checks(b, "#pb_sub_text_0 textarea, #pb_sub_text_0 input", "S", tab=True)
    await idle(b)
    await check_page_errors(b)


async def part_harness(b):
    await harness_load(b)
    await set_prompt(b, "")
    await asyncio.sleep(0.3)
    ta = "#txt2img_prompt textarea"
    await tac_checks(b, ta, "H", tab=False)

    # The popup switches fields without a close in between (input on another field): the class moves.
    neg = "#txt2img_neg_prompt textarea"
    await b.js(INSTALL % json.dumps(neg))
    await type_real(b, ta, ", ~sa")
    ok = await wait_open(b)
    await b.js("const e = document.querySelector(%s); e.value = '~sa'; e.setSelectionRange(3, 3);"
               "e.dispatchEvent(new Event('input', {bubbles: true})); return 1;" % json.dumps(neg))
    await asyncio.sleep(0.15)
    s_ta, s_neg = await st(b, ta), await st(b, neg)
    check(ok and s_neg["open"] and s_neg["marked"] and not s_ta["marked"] and s_neg["inline"] == "none"
          and s_ta["inline"] == "none",
          "W1 popup switched to the negative box: class moved there, both fake lists display none", [s_ta, s_neg])
    await b.js("document.querySelector(%s).blur(); document.querySelector(%s).blur(); return 1;"
               % (json.dumps(neg), json.dumps(ta)))
    await asyncio.sleep(0.15)
    check(not (await st(b, neg))["marked"] and not await b.js(OPEN), "W2 closed after blur, class removed")

    # TAC not installed (no sibling list): open, Tab accept, Escape - no error.
    img = "#img2img_prompt textarea"
    await type_real(b, img, "~sa")
    ok = await wait_open(b)
    marked = (await st(b, img))["marked"]
    await press(b, "Tab")
    await asyncio.sleep(0.15)
    s = await st(b, img)
    check(ok and marked and s["value"] == "~saber" and not s["marked"] and not s["open"],
          "N1 without a TAC list: open marks the field, Tab accepts, class removed", s)
    await type_real(b, img, " %P")
    ok = await wait_open(b)
    await press(b, "Escape")
    await asyncio.sleep(0.15)
    check(ok and not await b.js(OPEN), "N2 without a TAC list: Escape closes")
    await check_page_errors(b)


if __name__ == "__main__":
    run_part("tab", part_tab, env={"PB_EXTRA_BLOCKS": json.dumps(EXTRA)})
    run_part("harness", part_harness)
    finish()
