"""Form state helpers of the management tab (design notes sections 20, 23a and 26).

Pure Python, no gradio. "Modified" is decided without a stored snapshot: the current form values are
compared with the block the form belongs to, as it is saved on disk now (or with the blank form for a
new block). A switch to another block (tile) or New first auto-saves a modified form
(switch_action); see pb_core/ui/form.py. editing_line() is the "Editing: name" line that shows which block the
form belongs to (section 50: the loaded block is the target of Delete / Rename / Duplicate).

`values` everywhere is the flat list in the management tab's component order, i.e. the layout of
subrows.form_values(form, with_chance=True): FORM_FIELDS (name, category, block_slot, weight, active,
chance line, text, lora, the four ADetailer texts, bans, the four Forge Couple panel fields of section 56), then the
sub-block row values (names, texts, modes, slots, meta, chances).
The chance LINE (a computed hint), the row meta (identity) and the thumbnail are not compared;
thumbnail changes are passed separately as a "touched" flag.
"""

import hashlib
import html
import json
import math

from . import adetailer, bans, couple_switch, storage, subrows, subs


def data_key(blocks):
    """Short fingerprint of the saved data `blocks` (any JSON-shaped value), for the keys of two-step
    confirms (Delete, Restore backup, section 23a): a confirmation is valid
    only while the data it warned about is unchanged, so no event has to reset it. Key order does not
    matter; never raises."""
    try:
        s = json.dumps(blocks, sort_keys=True, ensure_ascii=False, default=repr)
    except (TypeError, ValueError):
        s = repr(blocks)
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:16]


def restore_key(file_name):
    """(key, count) of the two-step Restore backup confirm for backup `file_name` (section 23a fix 1): the key
    names the backup and the current data, so a save in between asks again. count = blocks now. When
    blocks.json cannot be read (storage.BlocksFileError, section 49 A) the key holds the file's size and
    mtime_ns instead and count is None, so Restore still works on a broken file."""
    try:
        current = storage.load_blocks()
    except storage.BlocksFileError:
        return repr((file_name, ("broken",) + (storage.file_stamp() or ()))), None
    return repr((file_name, data_key(current))), len(current)


def is_stale(seen, current):
    """True when a handler's view of the form is out of date (section 23a fix 6): `seen` is the form
    generation the browser had when the event was triggered, `current` the server's generation when the
    handler runs (a handler that reloaded / blanked the form in between changed it). Values are compared
    as text (a hidden Textbox sends strings); None counts as "0", the initial generation."""
    def norm(v):
        return "0" if v is None else str(v).strip()
    return norm(seen) != norm(current)


def _text(value):
    # Stripped string; None / non-strings count as "".
    return value.strip() if isinstance(value, str) else ""


def _number(value, default=None):
    # Numbers compare by value (1 == 1.0, 50 == 50.0); None / "" / whitespace give `default`.
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        value = float(value)
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return value
    return value


def _slot(value):
    # None / "" / whitespace = no slot; strings are stripped (same rule as subs.validate_slot).
    if isinstance(value, str):
        return value.strip() or None
    return value


def form_snapshot(values, count=subrows.ROW_COUNT):
    """Normalised, comparable snapshot of the form values (layout: see the module docstring).

    Normalised the way Save normalises: strings stripped, None == "", weight 1 == 1.0, chance
    None / "" / 50 / 50.0 equal, mode None = random (a blank row's mode), slot "" = None. Completely empty
    sub-block rows are dropped (Save ignores them), the order of the remaining rows is kept (it is saved)."""
    values = list(values)
    n_form = len(subrows.FORM_FIELDS)
    form = dict(zip(subrows.FORM_FIELDS, values[:n_form]))
    rows = subrows.rows_from_values(values[n_form:], count)
    kept = [[_text(r["name"]), _text(r["text"]), subrows.row_mode(r["mode"]), _slot(r["slot"]),
             _number(r["chance"], subs.DEFAULT_CHANCE)]
            for r in rows if not subrows.is_empty_row(r)]
    return {
        "name": _text(form["name"]),
        "category": _text(form["category"]),
        "block_slot": _slot(form["block_slot"]),
        "weight": _number(form["weight"]),
        "active": bool(form["active"]),
        "text": _text(form["text"]),
        "lora": _text(form["lora"]),
        "adetailer": adetailer.clean_texts([form[f] for f in subrows.ADETAILER_FIELDS]),
        "bans": bans.snapshot_value(form["bans"]),
        "couple": couple_switch.snapshot_value(*(form[f] for f in subrows.COUPLE_FIELDS)),
        "rows": kept,
    }


def blank_snapshot(count=subrows.ROW_COUNT):
    """Snapshot of the blank form ("New")."""
    return form_snapshot(subrows.form_values(subrows.blank_form(count), with_chance=True), count)


def block_snapshot(blocks, name, count=subrows.ROW_COUNT):
    """Snapshot of block `name` as stored in `blocks` (the form after picking it); blank if missing."""
    return form_snapshot(subrows.form_values(subrows.block_form(blocks, name, count), with_chance=True),
                         count)


def is_dirty(snapshot, values, thumb_touched=False, count=subrows.ROW_COUNT):
    """True when the form `values` differ from `snapshot` (None = the blank form) or the thumbnail was
    touched."""
    if thumb_touched:
        return True
    if not isinstance(snapshot, dict):
        snapshot = blank_snapshot(count)
    return form_snapshot(values, count) != snapshot


def is_modified(blocks, loaded, values, thumb_touched=False, count=subrows.ROW_COUNT):
    """Section 26: True when the form `values` differ from their source, i.e. block `loaded` as saved in
    `blocks` now (None, or a block that no longer exists = the blank form), or the thumbnail was
    touched since the form was loaded / saved / blanked."""
    return is_dirty(block_snapshot(blocks, loaded, count), values, thumb_touched, count)


def switch_action(stale, modified, save_error, draft=False):
    """What a block switch (tile, New, Put into form, Open next) does (section 26):
    "load" (the form is not modified, or it is stale: it was replaced after the event was triggered, so
    the values sent with the event are not the form on screen and must not be saved), "save" (modified
    and valid: save it, then load / blank) or "refuse" (modified and invalid: keep the form).
    Section 47 (user decision): while the form holds an unsaved LoRA draft (`draft` truthy: the server-side
    draft state set by "Put into form"), every switch is "draft": refused, nothing written, whatever the
    form looks like (also stale: the draft on screen is never auto-saved or dropped by a switch)."""
    if draft:
        return "draft"
    if stale or not modified:
        return "load"
    return "refuse" if save_error else "save"


def draft_refusal_message(form_name, draft_name=None):
    """Status text of a switch refused because the form holds an unsaved LoRA draft (section 47). The name is
    the form's current Name (the user may have edited it), else the drafted one; quoted like other status
    names (`x`, backticks removed so the quote cannot break)."""
    name = form_name.strip() if isinstance(form_name, str) else ""
    if not name:
        name = draft_name.strip() if isinstance(draft_name, str) else ""
    name = name.replace("`", "")
    shown = f" `{name}`" if name else ""
    return f"⚠ Unsaved LoRA draft{shown}: press Save to keep it, or Reload to discard it."


def refusal_message(error):
    """Status text of a refused switch: the validation error and what to do (unless the error already
    says it, e.g. "... Press Save to overwrite it, or Reload to discard.")."""
    error = (error or "").strip()
    if not error.startswith("⚠"):
        error = "⚠ " + error
    if "Reload" in error:
        return error
    return f"{error} Fix it or press Reload to discard."


# Section 50: the attribute that carries the loaded block's name for the JS (tile highlight); "" = no block loaded.
LOADED_ATTR = "data-pb-loaded"


def editing_line(loaded):
    """HTML of the line at the top of the form (section 50): "Editing: <b>name</b>" for the block the form
    belongs to (the loaded block, the target of Delete / Rename / Duplicate), or "New block - not saved yet"
    when none is loaded (None / ""). The name is HTML-escaped, in the text and in the LOADED_ATTR attribute
    that the tile highlight reads (promptblocks_30_tab.js); the wrapper is a <p> so the pb-hintline CSS
    shows it (an empty hint line without <p> is hidden)."""
    name = loaded.strip() if isinstance(loaded, str) else ""
    attr = html.escape(name, quote=True)
    if not name:
        return f'<p class="pb-editing pb-editing-new" {LOADED_ATTR}="">New block — not saved yet</p>'
    return f'<p class="pb-editing" {LOADED_ATTR}="{attr}">Editing: <b>{attr}</b></p>'
