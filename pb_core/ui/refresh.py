"""REFRESH handlers: bring lists and choices up to date after saved data changed.

data_refresh() is the in-response variant (used by a block switch whose auto-save wrote data); the
on_* handlers are the chained steps of wiring.after_data_change and the ↻ button.
"""
import gradio as gr

from .. import bans, guard, lora_draft, lora_inbox, storage, suggest
from .common import block_names, browser_values, category_names, keep_or_clear, slot_choices
from .groups import INBOX_OUTPUTS, SLOT_DROPDOWNS


def data_refresh(blocks, search_text, cat, cur_from, cur_backup):
    # Values for REFRESH_OUTPUTS after a write, as the chained sidebar.on_browser / on_categories_changed /
    # on_backups_changed (a value that no longer exists is cleared), except that the gallery's selected
    # index is cleared on purpose.
    items, names, note, filter_update = browser_values(blocks, search_text, cat)
    return (gr.Gallery(value=items, selected_index=None), names, note, filter_update,
            keep_or_clear(category_names(blocks), cur_from), on_backups_changed(cur_backup))


def on_refresh(lora_current, show_dismissed=False):
    # ↻ button, outputs TAB_REFRESH_OUTPUTS (inputs LORA_SCAN_INPUTS: the Create from LoRA dropdown's value, the
    # inbox's Show dismissed box): fresh block names (hand-edited data), fresh LoRA choices (section 47: new files,
    # used marks) and a scan of the LoRA draft inbox (section 47 step 3); the rest is chained.
    return ((gr.update(choices=block_names(storage.load_blocks())), *lora_list_values(lora_current))
            + inbox_values(show_dismissed, scan=True)[0])


def ask_again_visible(data):
    # Section 47 step 3b: "Ask the first-scan question again" only after the question was answered and while at
    # least one LoRA is "ignored" (the "only new" answer), i.e. while there is something to undo.
    return bool(data["root"]) and not data["baseline_needed"] and data["view"].get("ignored", 0) > 0


def inbox_values(show_dismissed, scan=False):
    # (values for INBOX_OUTPUTS, error or None) of the LoRA draft inbox (section 47 step 3; pure part:
    # lora_inbox.current). `scan`: look for new LoRA files first (Forge start, Refresh, the accordion's ↻).
    # Galleries are sent as component instances (selected index cleared, see common.gallery_unselect); an empty
    # gallery is hidden, the dismissed one also while Show dismissed is off.
    show = show_dismissed is True
    data = lora_inbox.current(show, scan)
    v, tiles = data["view"], data["tiles"]
    galleries = []
    for g in lora_inbox.GROUPS:
        items = [(t["image"], t["name"]) for t in tiles[g]]
        galleries.append(gr.Gallery(value=items, label=lora_inbox.gallery_label(g, len(v[g])),
                                    visible=bool(items) and (g != "dismissed" or show), selected_index=None))
    values = (gr.update(visible=data["baseline_needed"]), lora_inbox.question_html(data["unclaimed"]),
              gr.update(visible=bool(data["root"]) and not data["baseline_needed"]),
              lora_inbox.note_html(v, tiles, len(v["drafts"])), galleries[0], galleries[1],
              gr.update(visible=show), galleries[2], {g: [t["rel"] for t in tiles[g]] for g in lora_inbox.GROUPS},
              gr.update(visible=ask_again_visible(data)))
    assert len(values) == len(INBOX_OUTPUTS)
    return values, data["error"]


def lora_list_values(current):
    # Values for LORA_LIST_OUTPUTS (Create from LoRA, section 47): fresh choices (used marks from the saved
    # blocks); the value is kept while that LoRA is still listed (its preview too), else both are cleared.
    root = lora_draft.source_root()
    choices = lora_draft.current_choices(storage.load_blocks()) if root else []
    values = [v for _, v in choices]
    if current is not None and current in values:
        return gr.update(choices=choices), gr.update()
    return gr.update(choices=choices, value=None), lora_draft.preview_placeholder(root, len(choices))


def on_hints(seen_gen, cur_gen, c, bs, n, banned, *row_slots):
    # Outputs: HINT_OUTPUTS. Inputs: HINT_INPUTS (form_gen_seen, form_gen, category, block_slot, name, bans,
    # the row slot dropdowns). Refreshes the four hint lines from the form's current values after Refresh
    # (hand-edited data). Skipped when the form was reloaded / blanked after this chain was
    # triggered (stale values).
    if guard.is_stale(seen_gen, cur_gen):
        return gr.update(), gr.update(), gr.update(), gr.update()
    blocks = storage.load_blocks()
    return suggest.form_hints(c, bs, row_slots, blocks) + (bans.hint(n, c, banned, blocks),)


def on_categories_changed(current_from):
    # Outputs: CATEGORIES_OUTPUTS (category, cat_from). Only choices for the form's Category: the value
    # the user is editing stays as it is. The Rename category "from" dropdown keeps its value unless
    # that category is gone (then it is cleared).
    choices = category_names(storage.load_blocks())
    return gr.update(choices=choices), keep_or_clear(choices, current_from)


def on_slots_changed():
    # Outputs: SLOT_DROPDOWNS. Only choices, for the block slot and every row slot; values stay as
    # they are.
    choices = slot_choices()
    return tuple(gr.update(choices=choices) for _ in SLOT_DROPDOWNS)


def on_backups_changed(current):
    # Output: backups_dd. Fresh choices after anything that may have written a backup; the
    # value is dropped only if that backup is gone (pruned). A pending restore confirmation
    # does not need a reset here: its key holds the current data (guard.data_key), so a save
    # in between makes the next Restore press ask again.
    choices = storage.backup_choices()
    return keep_or_clear(choices, current, [v for _, v in choices])
