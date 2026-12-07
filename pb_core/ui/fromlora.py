"""CREATE FROM LORA (design notes section 47, step 2): the accordion above "More actions".

The pure part (choices, draft -> form, every text) is pb_core.lora_draft; the LoRA folder and Forge's alias
table come in through lora_draft.set_source (scripts/promptblocks.py, the devtools servers). Reading happens
only for the picked LoRA (select / Put); nothing is written here: "Put into form" is a block switch
(form.switch, exactly like New) that fills the form with a NEW unsaved block, whose thumbnail is saved by
the normal Save path.
"""
import itertools

import gradio as gr

from .. import lora_draft, storage, subrows
from .common import form_values_for, out, signal
from .form import form_load, switch
from .groups import FORM_INPUTS, FORM_OUTPUTS, HINT_OUTPUTS, LORA_PUT_OUTPUTS
from .refresh import inbox_values, lora_list_values

# Serial of the draft banner: every Put gives a new element (the JS hides an element once the form is
# saved or replaced).
_BANNER = itertools.count(1)


def on_list_refresh(current, show_dismissed=False):
    # The accordion's ↻ button, outputs LORA_SCAN_OUTPUTS (inputs LORA_SCAN_INPUTS): the LoRA list (same as the
    # tab's Refresh does for it) and a scan of the LoRA draft inbox (section 47 step 3; the JS presses this
    # button when the tab is opened).
    return lora_list_values(current) + inbox_values(show_dismissed, scan=True)[0]


def on_select(rel):
    # lora_pick.input (user selections only), output lora_preview. Reads this one LoRA; the form is not touched.
    if not rel:
        root = lora_draft.source_root()
        return lora_draft.preview_placeholder(root, 1 if root else 0)
    result = lora_draft.read_draft(rel, storage.load_blocks())
    image = None
    if result["ok"]:
        image = lora_draft.image_data_uri(lora_draft.load_preview_image(result["draft"]["thumb_source"],
                                                                     lora_draft.PREVIEW_IMAGE_PX))
    return lora_draft.preview_html(result, image)


def _draft_load(result, blocks, msg):
    # FORM_OUTPUTS values of a NEW block drafted from the read LoRA against `blocks` (the data after the
    # switch's auto-save, so the drafted name is still free): form_load's blank form of New (no loaded block,
    # new form generation, Rename's New name cleared) with the draft's fields and their hint lines, the LoRA
    # preview as Thumbnail (touched: the block has no such image on disk) and a "dirty" form signal (the Save
    # marker shows the form as modified). lora_draft = the drafted Name: from now on every switch is refused
    # until the form is saved or replaced by Reload / Delete / Restore (section 47).
    draft = lora_draft.redraft(result, blocks)["draft"]
    values, hints = form_values_for(blocks, subrows.form_values(lora_draft.draft_form(draft), with_chance=True))
    image = lora_draft.load_preview_image(draft["thumb_source"])
    loaded = list(form_load(blocks, None, msg))
    for key, value in [*zip(FORM_INPUTS, values), *zip(HINT_OUTPUTS, hints), ("thumb", image),
                       ("thumb_touched", image is not None), ("form_epoch", signal("dirty")),
                       ("lora_draft", draft["name"] or "draft")]:
        loaded[FORM_OUTPUTS.index(key)] = value
    return tuple(loaded)


def put(rel, draft, loaded, touched, seen_gen, cur_gen, img, search_text, cat, cur_from, cur_backup, vals):
    # The one "Put into form" path (the button, and "Open next" of the draft inbox, section 47 step 3):
    # (LORA_PUT_OUTPUTS values, filled?). The LoRA is read first: a missing one changes nothing (no auto-save).
    # Then the block switch of New (form.switch: a modified valid form is auto-saved, an invalid one or an open
    # draft refuses and nothing changes), with the draft instead of the blank form.
    result = lora_draft.read_draft(rel, storage.load_blocks())
    if not result["ok"]:
        return out(LORA_PUT_OUTPUTS, ("status", "⚠ " + result["error"])), False
    filled = []

    def fill(blocks, prefix):
        filled.append(True)
        return _draft_load(result, blocks, (prefix + " " if prefix else "") + lora_draft.PUT_MESSAGE)

    response = switch(None, False, draft, loaded, touched, seen_gen, cur_gen, img, search_text, cat, cur_from,
                      cur_backup, vals, fill=fill)
    banner = lora_draft.banner_html(result["rel"], next(_BANNER)) if filled else gr.update()
    return response + (banner,), bool(filled)


def on_put(rel, draft, loaded, touched, seen_gen, cur_gen, img, search_text, cat, cur_from, cur_backup, *vals):
    # "Put into form" (inputs LORA_PUT_INPUTS, outputs LORA_PUT_OUTPUTS): see put().
    return put(rel, draft, loaded, touched, seen_gen, cur_gen, img, search_text, cat, cur_from, cur_backup, vals)[0]

