"""Scenario: design notes section 49 step A - the management tab with an unreadable blocks.json.

preview_tab.py is started with PB_BROKEN_BLOCKS=1: the fixed block set is the newest backup and blocks.json is a
truncated JSON text. The tab must still be built with the error in the status line; Save and New must show the
error and leave the file byte-identical; /promptblocks/blocks answers with an "error" (no 500); Restore works in
two presses (confirm text for an unreadable file) and keeps the broken file as blocks.broken-*.json.

Starts preview_tab.py and a headless browser itself (both stopped at the end). Exit code 0 = all passed.
"""
import os

import devenv
from scenario_lib import (DATA_FILE, F, check, check_page_errors, expect, finish, idle, open_more, press, run_part,
                          settle, type_into, wait_for, WAIT)

BROKEN = b'{"version": 1, "blocks": {\n  "saber": {"category": "PCharacter",\n'
ERROR = "cannot be read: invalid JSON at line 3, column 1"


def raw():
    with open(DATA_FILE, "rb") as f:
        return f.read()


async def main(b):
    check(raw() == BROKEN, "0 scratch blocks.json is the broken text")
    await b.goto("http://127.0.0.1:%d/" % devenv.TAB_PORT, wait_for="#pb_status")
    ready = await wait_for(b, "return !!window.__pb && !!document.querySelector('#pb_save_btn') "
                              "&& !!document.querySelector('#pb_save_btn').title;", WAIT)
    check(ready, "1 tab built and set up by the JS")
    await idle(b)
    st = await F(b)
    expect("1 status shows the error", st, status_has=ERROR)
    expect("1 status names Backups", st, status_has="More actions -> Backups")
    tiles = await b.js("return document.querySelectorAll('#pb_gallery button.thumbnail-item').length;")
    check(tiles == 0, "1 no tiles", tiles)
    check(await b.js("return !!document.querySelector('#pb_restore_btn');"), "1 Restore button exists")

    body = await b.js("const r = await fetch('/promptblocks/blocks'); return {status: r.status, body: await r.json()};")
    check(body["status"] == 200 and ERROR in (body["body"].get("error") or "") and body["body"].get("blocks") == {},
          "2 /promptblocks/blocks: 200 with error and no blocks", {"status": body["status"],
                                                                 "error": body["body"].get("error")})

    await type_into(b, "#pb_name textarea, #pb_name input", "neu")
    await type_into(b, "#pb_category input", "PCharacter")
    await type_into(b, "#pb_text textarea", "some text")
    await press(b, "#pb_save_btn")
    expect("3 Save: refused with the error", await F(b), status_has=ERROR, name="neu")
    check(raw() == BROKEN, "3 Save: blocks.json unchanged")

    await press(b, "#pb_new_btn")
    expect("4 New with a modified form (auto-save): refused with the error", await F(b), status_has=ERROR,
           name="neu")
    check(raw() == BROKEN, "4 New: blocks.json unchanged")

    await open_more(b)
    await b.click("#pb_backups input")
    listed = await wait_for(b, "return !!document.querySelector('#pb_backups ul.options li');", WAIT)
    first = await b.js("const li = document.querySelector('#pb_backups ul.options li'); if (!li) return null;"
                       "document.querySelectorAll('#pbopt').forEach(e => e.removeAttribute('id'));"
                       "li.id = 'pbopt'; return li.getAttribute('data-value') || li.innerText.trim();")
    check(listed and bool(first), "5 a backup is listed", first)
    await b.click("#pbopt")  # the Backups dropdown has no listener of its own
    await settle(b)
    await press(b, "#pb_restore_btn")
    expect("5 Restore, first press asks (unreadable file)", await F(b), status_has="replaces the unreadable")
    check(raw() == BROKEN, "5 first Restore press: blocks.json unchanged")
    await press(b, "#pb_restore_btn")
    expect("6 Restore, second press", await F(b), status_has="Restored the backup", name="")
    check(raw() != BROKEN and b'"saber"' in raw(), "6 restored data on disk")
    folder = os.path.dirname(DATA_FILE)
    kept = [n for n in os.listdir(folder) if n.startswith("blocks.broken-")]
    check(len(kept) == 1, "6 broken file kept as blocks.broken-*.json", kept)
    if kept:
        with open(os.path.join(folder, kept[0]), "rb") as f:
            check(f.read() == BROKEN, "6 broken copy is byte-identical")
    await idle(b)
    tiles = await b.js("return document.querySelectorAll('#pb_gallery button.thumbnail-item').length;")
    check(tiles == 5, "6 browser shows the restored blocks", tiles)

    await check_page_errors(b)


if __name__ == "__main__":
    run_part("tab", main, env={"PB_BROKEN_BLOCKS": "1"})
    finish()
