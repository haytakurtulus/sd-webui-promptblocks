"""LoRA DRAFT INBOX (design notes section 47, step 3), inside "Create from LoRA".

The pure part (storage, scan, groups, tiles, texts) is pb_core.lora_inbox. Here: the component values of
groups.INBOX_OUTPUTS and the handlers of the inbox's own buttons / galleries. The values of INBOX_OUTPUTS come
from refresh.inbox_values; scans happen only on Forge start (layout build), the tab's Refresh
(refresh.on_refresh) and the accordion's ↻ (fromlora.on_list_refresh, which the JS also presses when the tab is
opened). A tile click selects the LoRA in the dropdown and shows its preview, like picking it there (the form is
untouched); "Open next" is "Put into form" (fromlora.put, the one block-switch path) of the first waiting draft.
"""
import gradio as gr

from .. import lora_inbox
from .common import gallery_unselect, out
from .fromlora import on_select, put
from .groups import INBOX_OUTPUTS, LORA_PUT_OUTPUTS, OPEN_NEXT_OUTPUTS
from .refresh import inbox_values


def on_view(show_dismissed):
    # Show dismissed (input: user only) and the follow-up step after Save / Delete / Restore: no scan.
    return inbox_values(show_dismissed)[0]


def _after_write(store, message, show_dismissed):
    # Save the store; INBOX_ACTION_OUTPUTS with the message (or the write error).
    error = lora_inbox.save(store)
    values, _ = inbox_values(show_dismissed)
    return (("⚠ " + error) if error else message,) + values


def make_baseline(add_all):
    def on_baseline(show_dismissed):
        # "Add them as drafts" / "Only LoRAs added from now on" (INBOX_ACTION_OUTPUTS). Asked once: a second
        # answer (e.g. from another browser tab) changes nothing.
        root, listing = lora_inbox.listing_now()
        store, n, changed = lora_inbox.choose_baseline(lora_inbox.load(), listing, add_all)
        if not root or not changed:
            values, _ = inbox_values(show_dismissed)
            return ("The first-scan question was already answered.",) + values
        return _after_write(store, lora_inbox.baseline_message(add_all, n), show_dismissed)
    return on_baseline


def on_ask_again(show_dismissed):
    # "Ask the first-scan question again" (section 47 step 3b, INBOX_ACTION_OUTPUTS): the ignored entries are
    # removed and the choice reset, then a scan shows the question with the current count. No confirm: the
    # question itself is the confirm.
    store, n, changed = lora_inbox.ask_again(lora_inbox.load())
    if not changed:
        values, _ = inbox_values(show_dismissed)
        return (lora_inbox.ask_again_message(0),) + values
    error = lora_inbox.save(store)
    values, _ = inbox_values(show_dismissed, scan=True)
    return (("⚠ " + error) if error else lora_inbox.ask_again_message(n),) + values


def on_dismiss(rel, show_dismissed):
    # Dismiss: the LoRA selected in the dropdown (a tile click selects it), if it is a waiting draft.
    store, n = lora_inbox.dismiss(lora_inbox.load(), rel)
    if not n:
        values, _ = inbox_values(show_dismissed)
        return (lora_inbox.dismiss_message(rel, 0),) + values
    return _after_write(store, lora_inbox.dismiss_message(rel, n), show_dismissed)


def on_dismiss_all(names, show_dismissed):
    # Dismiss all shown: every tile of the two waiting galleries as rendered (lora_inbox_names).
    names = names if isinstance(names, dict) else {}
    shown = [r for g in ("drafts", "noinfo") for r in (names.get(g) or [])]
    store, n = lora_inbox.dismiss(lora_inbox.load(), shown)
    if not n:
        values, _ = inbox_values(show_dismissed)
        return (lora_inbox.dismiss_all_message(0),) + values
    return _after_write(store, lora_inbox.dismiss_all_message(n), show_dismissed)


def on_restore(rel, show_dismissed):
    # Restore: the LoRA selected in the dropdown, if it is a dismissed draft, back to waiting.
    store, ok = lora_inbox.restore(lora_inbox.load(), rel)
    if not ok:
        values, _ = inbox_values(show_dismissed)
        return (lora_inbox.restore_message(rel, False),) + values
    return _after_write(store, lora_inbox.restore_message(rel, True), show_dismissed)


def make_tile(group):
    def on_tile(evt: gr.SelectData, names):
        # A tile click: select the LoRA in the dropdown and show its preview (as picking it there; the form is
        # not touched), clear the gallery's selection so the same tile fires again. Outputs
        # groups.inbox_tile_outputs(gallery). The event data must be the first parameter.
        rels = names.get(group) if isinstance(names, dict) else None
        index = evt.index
        rel = None
        if isinstance(rels, list) and isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(rels):
            rel = rels[index]
        if rel is None:
            return gr.update(), gr.update(), gallery_unselect()
        return gr.update(value=rel), on_select(rel), gallery_unselect()
    return on_tile


def on_open_next(draft, loaded, touched, seen_gen, cur_gen, img, search_text, cat, cur_from, cur_backup, *vals):
    # "Open next" (inputs SWITCH_INPUTS, outputs OPEN_NEXT_OUTPUTS): Put into form of the first waiting draft
    # (newest first; the "waiting for info" group is opened by clicking its tile, then Put into form). Refused
    # like Put while a draft is open or the form is invalid; on success the dropdown and preview show the LoRA.
    data = lora_inbox.current()
    rel = lora_inbox.first_waiting(data["view"])
    if rel is None:
        msg = "⚠ No draft waiting."
        if data["view"]["noinfo"]:
            msg += " LoRAs waiting for info: click a tile, then Put into form."
        return out(OPEN_NEXT_OUTPUTS, ("status", msg))
    response, filled = put(rel, draft, loaded, touched, seen_gen, cur_gen, img, search_text, cat, cur_from,
                           cur_backup, vals)
    assert len(response) == len(LORA_PUT_OUTPUTS)
    if not filled:
        return response + (gr.update(), gr.update())
    return response + (gr.update(value=rel), on_select(rel))

