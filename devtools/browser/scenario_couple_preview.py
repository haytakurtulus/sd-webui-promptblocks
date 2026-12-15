"""Scenario: design notes section 53 - the accordion preview shows Forge Couple regions and per-face
ADetailer texts. Real Gradio page (preview_accordion.py with PB_COUPLE=1: Forge Couple-like and
ADetailer-like widgets built with the same Gradio components / labels / elem_ids / classes as the real
extensions, the real /promptblocks/preview route, "Forge Couple integration" on).

Checks: the JS reads Couple's widgets (also while Couple's accordion is closed) and ADetailer's 1st tab;
real clicks on Couple's Enable / Global Effect / Tile Direction refresh the preview; region lines,
"ADetailer face k" lines, the Vertical note, the "/n" separator hint, the integration-off note; Couple
Enable off -> the request carries the couple values but the preview shows the old single text.
Review fixes (section 52): per-region "Occupied slots" line; Couple's Common Prompts "Syntax" radio is read
(common_parser) and a definition spanning lines gives the Common Prompts note; Syntax "off" removes it.
Section 56 step 2: readCouple also sends "background_weight"; with Couple's Enable off a block with a Couple
setting gives the "Forge Couple: on by ~duo ..." line and region lines of the block's settings.

Section 54 P6 (second part, page WITHOUT Couple / ADetailer widgets, PB_AD_BLOCKS=1): the request carries
add_adetailer / keep_loras (no couple / adetailer keys); clicking "Add ADetailer text" refreshes the preview
and hides / shows the "ADetailer 1st" line.

Starts preview_accordion.py and a headless browser itself (both stopped at the end). Exit code 0 = all passed.
"""
import asyncio
import json

from scenario_lib import (TA, TAB_URL, check, click, finish, key, run_part, set_prompt, type_text, wait_for)

ROOT = "#forge_couple_t2i"
PREVIEW = "#pb_preview_txt2img"
REGIONS = ("return [...document.querySelectorAll('%s .pb-preview-region')].map(e => e.textContent);" % PREVIEW)
FACES = ("return [...document.querySelectorAll('%s .pb-preview-face')].map(e => e.textContent);" % PREVIEW)
NOTES = ("return [...document.querySelectorAll('%s .pb-preview-note')].map(e => e.textContent);" % PREVIEW)
SLOTS = ("return [...document.querySelectorAll('%s .pb-preview-slots')].map(e => e.textContent);" % PREVIEW)
CMP = "#forge_couple_cmp_t2i"
SWITCH = ("return [...document.querySelectorAll('%s .pb-preview-couple-switch')].map(e => e.textContent);"
          % PREVIEW)
SINGLE = ("return [...document.querySelectorAll('%s .pb-preview-text:not(.pb-preview-region)')]"
          ".map(e => e.textContent);" % PREVIEW)
LAST_BODY = "return window.__pvBodies.length ? window.__pvBodies[window.__pvBodies.length - 1] : null;"
PROMPT = "masterpiece, 2girls\n~saber\n~rin"

NOTE_OFF = ("⚠ Forge Couple is on, but PromptBlocks' Couple integration is off"
            " (Settings -> PromptBlocks)")
NOTE_SEP = "⚠ Couple separator '/n' is literal text; use \\n or leave it empty for new lines"
NOTE_COMMON = ("⚠ Forge Couple Common Prompts ({ }): a definition spans the Couple separator; Couple"
               " rewrites it before splitting the prompt, so regions may shift. Keep each definition on"
               " one line.")
NOTE_VERTICAL = ("⚠ Basic Vertical: per-face ADetailer routing needs Horizontal;"
                 " ADetailer texts go to every face.")


def radio_label(value):
    return '%s label[data-testid="%s-radio-label"]' % (ROOT, value)


async def wait_lines(b, js, want, label, timeout=8):
    ok = await wait_for(b, "const v = (() => { %s })(); return JSON.stringify(v) === JSON.stringify(%s);"
                        % (js, json.dumps(want)), timeout)
    got = await b.js(js)
    check(ok and got == want, label, got)


async def backspace(b, times=1):
    for _ in range(times):
        for t in ("rawKeyDown", "keyUp"):
            await b.cmd("Input.dispatchKeyEvent", type=t, key="Backspace", code="Backspace",
                        windowsVirtualKeyCode=8)


async def fetches(b):
    return await b.js("return window.__pvBodies.length;")


async def main(b):
    await b.goto(TAB_URL, wait_for=ROOT)
    assert await wait_for(b, "return !!document.querySelector('.pb-popup');", 30), "accordion JS not ready"
    # Record every preview request body.
    await b.js("window.__pvBodies = []; const f = window.fetch; window.fetch = (u, o) => {"
               " if (String(u).includes('/promptblocks/preview')) window.__pvBodies.push(JSON.parse(o.body));"
               " return f(u, o); }; return 1;")
    await asyncio.sleep(0.4)

    # ---- reading the widgets while Couple's accordion is still closed
    closed = await b.js("return document.querySelector('%s .fc_separator').offsetParent === null;" % ROOT)
    check(closed, "53: Couple accordion starts closed")
    got = await b.js("return PromptBlocks.accordion.readCouple('txt2img');")
    check(got == {"enable": False, "compatibility": True, "mode": "Basic", "separator": "",
                  "direction": "Horizontal", "background": "None", "use_tile": False, "common_parser": "{ }",
                  "background_weight": 0.5},
          "53: Couple widgets read from the DOM (closed accordion)", got)
    got = await b.js("return PromptBlocks.accordion.readAdetailer('txt2img');")
    check(got == {"enable": False, "tab_enable": True, "model": "face_yolov8n.pt", "prompt": ""},
          "53: ADetailer 1st tab + hidden global Enable read from the DOM", got)
    check(await b.js("return PromptBlocks.accordion.readCouple('img2img');") is None,
          "53: no Couple widgets in img2img -> null")

    # ---- Couple Enable off: the request carries the values, the preview is the old single text
    await set_prompt(b, PROMPT)
    await asyncio.sleep(1.2)
    body = await b.js(LAST_BODY)
    check(body and body.get("couple", {}).get("enable") is False and body.get("add_adetailer") is True
          and body.get("keep_loras") is True and body.get("adetailer", {}).get("model") == "face_yolov8n.pt",
          "53: request has couple / adetailer / checkbox values", body)
    check(await b.js(REGIONS) == [] and await b.js(SINGLE) == ["masterpiece, 2girls\nsaber text\nrin text"],
          "53: Couple off -> old single text", await b.js(SINGLE))
    check(await b.js(NOTES) == [], "53: Couple off -> no notes", await b.js(NOTES))

    # ---- section 56: Couple Enable off + a used block with a Couple setting -> the preview switches it on
    await set_prompt(b, "masterpiece, ~duo")
    await wait_lines(b, SWITCH, ["\U0001f500 Forge Couple: on by ~duo (Horizontal, First Line, 0.5)"],
                     "56: block setting -> switch line (Couple Enable off)")
    await wait_lines(b, REGIONS, ["Background: masterpiece, 2girls", "Region 1: saber text", "Region 2: rin text"],
                     "56: regions follow the block's settings (First Line)")
    body = await b.js(LAST_BODY)
    check(body and body.get("couple", {}).get("enable") is False
          and body.get("couple", {}).get("background_weight") == 0.5,
          "56: request carries the raw panel (Enable off, weight)", body)
    await set_prompt(b, PROMPT)
    await wait_lines(b, SWITCH, [], "56: prompt without the block -> no switch line")
    check(await b.js(REGIONS) == [] and await b.js(SINGLE) == ["masterpiece, 2girls\nsaber text\nrin text"],
          "56: back to the single text", await b.js(SINGLE))

    # ---- real clicks: open Couple, Enable -> three regions (Global Effect None)
    await click(b, ROOT + " > .label-wrap")
    check(await wait_for(b, "return document.querySelector('%s .fc_separator').offsetParent !== null;" % ROOT, 5),
          "53: Couple accordion opened")
    n0 = await fetches(b)
    await click(b, ROOT + " .fc-checkbox label")
    await wait_lines(b, REGIONS, ["Region 1: masterpiece, 2girls", "Region 2: saber text", "Region 3: rin text"],
                     "53: Enable click -> one line per region")
    check(await fetches(b) == n0 + 1, "53: exactly one preview request for the click", await fetches(b) - n0)
    check(await b.js(SINGLE) == [], "53: no single text line with regions")
    # Horizontal, ADetailer off (global Enable) -> no face lines.
    check(await b.js(FACES) == [], "53: ADetailer off -> no face lines", await b.js(FACES))

    # ---- Global Effect: First Line
    await click(b, radio_label("First Line"))
    await wait_lines(b, REGIONS, ["Background: masterpiece, 2girls", "Region 1: saber text", "Region 2: rin text"],
                     "53: First Line -> Background + Region 1..2")

    # ---- ADetailer global Enable on (Forge's inputAccordion.js sets the hidden checkbox + "input")
    await b.js("const c = document.querySelector('#script_txt2img_adetailer_ad_main_accordion-checkbox input');"
               " c.checked = true; c.dispatchEvent(new Event('input', {bubbles: true})); return 1;")
    await wait_lines(b, FACES, ["ADetailer face 1: masterpiece, saber text, blue eyes",
                                "ADetailer face 2: masterpiece, rin text, green eyes"],
                     "53: ADetailer on, empty prompt -> automatic face prompts")
    ad_tabs = await b.js("return [...document.querySelectorAll('%s .pb-preview-ad:not(.pb-preview-face)')]"
                         ".map(e => e.textContent);" % PREVIEW)
    check(ad_tabs == [], "53: the 1st tab's every-face line is replaced by the face lines", ad_tabs)

    # ---- the accordion's "Add ADetailer text" off -> no face lines
    await click(b, "#pb_accordion_txt2img > .label-wrap")
    await asyncio.sleep(0.3)
    await b.js("document.querySelector('%s').scrollIntoView({block: 'start'}); return 1;" % PREVIEW)
    await asyncio.sleep(0.2)
    await b.shot("couple_preview_regions.png")
    await click(b, "#pb_add_adetailer_txt2img label")
    await wait_lines(b, FACES, [], "53: Add ADetailer text off -> no face lines")
    await click(b, "#pb_add_adetailer_txt2img label")
    await wait_lines(b, FACES, ["ADetailer face 1: masterpiece, saber text, blue eyes",
                                "ADetailer face 2: masterpiece, rin text, green eyes"],
                     "53: Add ADetailer text on again -> face lines back")

    # ---- Vertical -> no face lines, note
    await click(b, radio_label("Vertical"))
    await wait_lines(b, NOTES, [NOTE_VERTICAL], "53: Vertical -> note, faces not routed")
    check(await b.js(FACES) == [], "53: Vertical -> no face lines", await b.js(FACES))
    await click(b, radio_label("Horizontal"))
    await wait_lines(b, NOTES, [], "53: Horizontal again -> no note")

    # ---- review fix 2: occupied slots per region
    await set_prompt(b, "masterpiece, 2girls\n~saber, ~cape\n~rin")
    await wait_lines(b, SLOTS, ["Occupied slots: Region 1: Back"], "52 fix: occupied slots per region")
    # ---- review fix 5: Common Prompts definition spanning the separator ("{ }" is Couple's default)
    await set_prompt(b, "{c: masterpiece,\n2girls}\n~saber\n~rin")
    await wait_lines(b, NOTES, [NOTE_COMMON], "52 fix: Common Prompts definition across lines -> note")
    check((await b.js(LAST_BODY) or {}).get("couple", {}).get("common_parser") == "{ }",
          "52 fix: request carries Couple's Syntax value", await b.js(LAST_BODY))
    await click(b, CMP + " > .label-wrap")
    check(await wait_for(b, "return document.querySelector('%s input[type=radio][value=\"off\"]')"
                            ".offsetParent !== null;" % CMP, 5), "52 fix: Common Prompts accordion opened")
    await click(b, '%s label[data-testid="off-radio-label"]' % CMP)
    await wait_lines(b, NOTES, [], "52 fix: Syntax off -> no Common Prompts note")
    check((await b.js(LAST_BODY) or {}).get("couple", {}).get("common_parser") == "off",
          "52 fix: Syntax radio 'off' read", await b.js(LAST_BODY))
    await set_prompt(b, PROMPT)
    await wait_lines(b, SLOTS, [], "52 fix: no slots -> no slots line")

    # ---- separator typo "/n"
    await click(b, ROOT + " .fc_separator input")
    await type_text(b, "/n")
    await wait_lines(b, NOTES, [NOTE_SEP], "53: '/n' separator -> hint")
    check(await b.js(REGIONS) == [], "53: '/n' separator, prompt without '/n' -> no regions",
          await b.js(REGIONS))
    await backspace(b, times=2)
    await wait_lines(b, NOTES, [], "53: separator cleared -> hint gone")

    # ---- integration setting off -> old display + note
    await click(b, "#pa_couple_setting")
    await wait_for(b, "return (document.querySelector('#pa_couple_setting_value textarea, "
                      "#pa_couple_setting_value input') || {}).value === 'False';", 10)
    await click(b, "#pb_reroll_txt2img")
    await wait_lines(b, NOTES, [NOTE_OFF], "53: setting off -> integration-off note")
    check(await b.js(REGIONS) == [] and len(await b.js(SINGLE)) == 1, "53: setting off -> single text")

    # ---- no Couple typing loop: an unrelated prompt edit sends one request per debounce
    await click(b, TA)
    n1 = await fetches(b)
    await key(b, "End", ctrl=True)
    await type_text(b, ", x")
    await asyncio.sleep(1.5)
    check(await fetches(b) - n1 == 1, "53: prompt typing -> one debounced request", await fetches(b) - n1)

    errs = await b.js("return window.__errors;")
    check(not errs, "53: no page errors", errs)


AD_LINES = ("return [...document.querySelectorAll('%s .pb-preview-ad')].map(e => e.textContent);" % PREVIEW)


async def no_couple(b):
    """Section 54 P6: without Couple widgets the accordion's ADetailer checkboxes still reach the preview."""
    await b.goto(TAB_URL, wait_for="#pb_add_adetailer_txt2img")
    assert await wait_for(b, "return !!document.querySelector('.pb-popup');", 30), "accordion JS not ready"
    await b.js("window.__pvBodies = []; const f = window.fetch; window.fetch = (u, o) => {"
               " if (String(u).includes('/promptblocks/preview')) window.__pvBodies.push(JSON.parse(o.body));"
               " return f(u, o); }; return 1;")
    await asyncio.sleep(0.4)
    check(await b.js("return document.querySelector('%s') === null;" % ROOT), "P6: page has no Couple widgets")
    check(await b.js("return PromptBlocks.accordion.readCouple('txt2img');") is None, "P6: readCouple -> null")
    await set_prompt(b, "~saber, ~rin")
    await wait_lines(b, AD_LINES, ["ADetailer 1st: + blue eyes, green eyes"], "P6: ADetailer line without Couple")
    body = await b.js(LAST_BODY)
    check(body is not None and sorted(body) == ["add_adetailer", "keep_loras", "prompt", "seed"]
          and body["add_adetailer"] is True and body["keep_loras"] is True,
          "P6: request without Couple carries only the two checkbox values extra", body)

    await click(b, "#pb_accordion_txt2img > .label-wrap")
    await asyncio.sleep(0.3)
    n0 = await fetches(b)
    await click(b, "#pb_add_adetailer_txt2img label")
    await wait_lines(b, AD_LINES, [], "P6: Add ADetailer text off -> no ADetailer line (no Couple)")
    body = await b.js(LAST_BODY)
    check(body is not None and body.get("add_adetailer") is False and "couple" not in body
          and "adetailer" not in body, "P6: request has add_adetailer false, no couple keys", body)
    check(await fetches(b) == n0 + 1, "P6: exactly one preview request for the click", await fetches(b) - n0)
    await click(b, "#pb_keep_loras_adetailer_txt2img label")
    check(await wait_for(b, "const v = (() => { %s })(); return !!v && v.keep_loras === false;" % LAST_BODY, 5),
          "P6: Keep main LoRAs click refreshes the preview (keep_loras false)", await b.js(LAST_BODY))
    await click(b, "#pb_add_adetailer_txt2img label")
    await wait_lines(b, AD_LINES, ["ADetailer 1st: + blue eyes, green eyes"],
                     "P6: Add ADetailer text on again -> line back")

    errs = await b.js("return window.__errors;")
    check(not errs, "P6: no page errors", errs)


if __name__ == "__main__":
    run_part("accordion", main, env={"PB_COUPLE": "1"})
    run_part("accordion", no_couple, env={"PB_AD_BLOCKS": "1"})
    finish()
