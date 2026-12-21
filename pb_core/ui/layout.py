"""LAYOUT of the management tab: creates every component, in DOM order, and nothing else.

build() must run inside the tab's `gr.Blocks` context. It returns a Components object: every component
under a key (the attribute name, e.g. `c.name`, `c.sub_name_0`). The keys are the names used by
groups.py; no event listener is attached here (see wiring.py).
"""
import gradio as gr

from .. import adetailer, browser, couple, couple_switch, guard, lora_draft, lora_inbox, storage, subrows, subs
from . import refresh as ui_refresh
from .common import MODE_CHOICES, N_SUBS, browser_gallery, category_names, rows_to_values
from .groups import AD_TEXTS
from .help_text import CHEAT_SHEET

# Column widths of the sub-block rows; the header line uses the same values so the titles line up.
_SUB_COLS = {"name": (2, 100), "text": (5, 160), "mode": (2, 110), "chance": (1, 58), "slot": (2, 110)}
_MOVE_BTN_WIDTH = 36


class Components:
    """Every component of the tab by key: `c.add(key, component)` while building, `c.<key>` to read one,
    `c.pick(keys)` for the component list of a groups.py key list. Keys are unique."""

    def __init__(self):
        self._all = {}

    def add(self, key, component):
        assert key not in self._all, key
        self._all[key] = component
        return component

    def __getattr__(self, key):
        try:
            return self.__dict__["_all"][key]
        except KeyError:
            raise AttributeError(key) from None

    def pick(self, keys):
        return [self._all[k] for k in keys]


def build():
    c = Components()
    _states(c)
    # Section 49 A: an unreadable blocks.json must not stop the tab from being built (Forge would drop it and
    # Backups / Restore would be out of reach): build it with no blocks and the error in the status line.
    try:
        initial_blocks, initial_status = storage.load_blocks(), ""
    except storage.BlocksFileError as e:
        initial_blocks, initial_status = {}, "⚠ " + str(e)
    initial_browser = browser_gallery(initial_blocks, "", browser.ALL_CATEGORIES)

    # 1. Cheat sheet. (The action bar - New, Save, Reload, ↻ - and the status line sit at the top of the form
    # column, next to the "Editing: name" line; the floating Save button is at the end.)
    with gr.Accordion("How it works", open=False, elem_id="pb_help"):
        gr.Markdown(CHEAT_SHEET)

    # 2. Three columns: block browser | form | thumbnail + actions.
    with gr.Row(elem_id="pb_main"):
        _browser_column(c, initial_blocks, initial_browser)
        _form_column(c, initial_blocks, initial_status)
        _right_column(c, initial_blocks)

    # 2b. Health report (section 18): full width under the three columns, filled by Check all blocks.
    with gr.Accordion("Health report", open=False, elem_id="pb_health") as health_acc:
        c.add("health_acc", health_acc)
        c.add("health_md", gr.Markdown("Press *Check all blocks* (under *More actions*) to run the check.",
                                       elem_id="pb_health_report"))

    _footer(c)
    return c


def _states(c):
    c.add("pending_delete", gr.State(None))
    # File name of the backup whose Restore was pressed once (two-step confirm, like Delete).
    c.add("pending_restore", gr.State(None))
    # Key of the category merge that was announced by the first Rename category press.
    c.add("pending_cat_rename", gr.State(None))
    # The block the form belongs to (None = a new / blank / duplicated form): THE loaded block (section 50).
    # "Modified" (section 26) compares the form with this block as saved on disk, and Duplicate / Rename /
    # Delete act on it (never on the Name field, CLAUDE.md 2b). Every handler that writes it also writes the
    # visible "Editing: name" line (component "editing", guard.editing_line).
    c.add("loaded_block", gr.State(None))
    # Whether the user changed the thumbnail since the form was loaded / saved / blanked: the image
    # itself is not compared with the file on disk.
    c.add("thumb_touched", gr.State(False))
    # Form generation (see common._GEN): the server's value; its browser-side copy (form_gen_seen) is a
    # hidden Textbox created in _footer.
    c.add("form_gen", gr.State("0"))
    # Section 47: the drafted Name while the form holds an unsaved draft of "Put into form", else None. Server-side
    # truth for "switching away is refused" (the banner is only its JS picture): set by fromlora.on_put, cleared
    # by every form load (FORM_OUTPUTS: switch, Reload, Delete, Restore) and by a successful Save.
    c.add("lora_draft", gr.State(None))


def _action_bar(c, status=""):
    """Top of the form column: the "Editing: name" line (left) and New / Save / Reload / ↻ (right) on one
    row that wraps the buttons onto their own line when the column is narrow (style.css, #pb_topline), then
    the status line. elem_ids are fixed: the JS and the browser scenarios look them up."""
    with gr.Row(elem_id="pb_topline", equal_height=False):
        # Section 50: which block the form belongs to (loaded_block), i.e. the target of Delete / Rename /
        # Duplicate. Its data-pb-loaded attribute drives the tile highlight (promptblocks_30_tab.js).
        c.add("editing", gr.HTML(guard.editing_line(None), elem_id="pb_editing", elem_classes=["pb-hintline"]))
        with gr.Row(elem_id="pb_topline_btns"):
            c.add("new_btn", gr.Button("New", scale=0, min_width=80, elem_id="pb_new_btn",
                                       elem_classes=["pb-bar-btn"]))
            c.add("save_btn", gr.Button("Save", variant="primary", scale=0, min_width=80,
                                        elem_id="pb_save_btn", elem_classes=["pb-bar-btn"]))
            c.add("reload_btn", gr.Button("Reload", scale=0, min_width=80, elem_id="pb_reload_btn",
                                          elem_classes=["pb-bar-btn"]))
            c.add("refresh_btn", gr.Button("↻", scale=0, min_width=38, elem_id="pb_refresh_btn",
                                           elem_classes=["pb-bar-btn", "pb-icon-btn"]))
    c.add("status", gr.Markdown(status, elem_id="pb_status"))


def _browser_column(c, blocks, initial_browser):
    with gr.Column(scale=2, min_width=240, elem_id="pb_browser"):
        # Section 40: full-content search + quick filters (browser.filter_names).
        c.add("search", gr.Textbox(label="Search", placeholder="name or content; :off :subs :weight>5 …",
                                   lines=1, max_lines=1, elem_id="pb_search"))
        c.add("cat_filter", gr.Dropdown(label="Category",
                                        choices=browser.category_filter_choices(blocks),
                                        value=browser.ALL_CATEGORIES, interactive=True, filterable=False,
                                        elem_id="pb_cat_filter"))
        # Section 56 step 3: the form's Forge Couple panel sits here (owner decision), so it is in sight without
        # scrolling when shown; its fields still belong to the form (groups.py lists them by key).
        _couple_panel(c)
        c.add("gallery", gr.Gallery(value=initial_browser["items"], label="Blocks", show_label=False,
                                    columns=3, height=460, allow_preview=False, object_fit="cover",
                                    show_download_button=False, show_share_button=False,
                                    interactive=False, elem_id="pb_gallery"))
        c.add("browser_note", gr.Markdown(initial_browser["note"], elem_classes=["pb-hintline"],
                                          elem_id="pb_browser_note"))
        with gr.Row(elem_id="pb_browser_bulk"):
            c.add("enable_shown_btn", gr.Button("Enable shown", size="sm", min_width=0,
                                                elem_id="pb_enable_shown_btn"))
            c.add("disable_shown_btn", gr.Button("Disable shown", size="sm", min_width=0,
                                                 elem_id="pb_disable_shown_btn"))
        # Section 44: read-only weight chart. Everything inside is drawn by promptblocks_40_weights.js while
        # the accordion is open; no Gradio events.
        with gr.Accordion("Weights", open=False, elem_id="pb_weights_acc"):
            gr.HTML('<div class="pb-w-root"></div>', elem_id="pb_weights")
        # The names in the order they were rendered: a clicked index maps back through this.
        c.add("browser_names", gr.State(initial_browser["names"]))


def _form_column(c, blocks, status=""):
    with gr.Column(scale=4, elem_id="pb_left"):
        # "Editing: name" + action buttons, then the status line.
        _action_bar(c, status)
        # Section 47: "⚙ Draft from LoRA ..." marker of a form filled by "Put into form" (fromlora.on_put). The
        # JS hides it once the form is saved or replaced (a "clean" form signal); empty = takes no room.
        c.add("draft_banner", gr.HTML("", elem_id="pb_draft_banner"))
        with gr.Group(elem_id="pb_block_group"):
            with gr.Row():
                c.add("name", gr.Textbox(label="Name", elem_id="pb_name"))
                c.add("category", gr.Dropdown(label="Category", choices=category_names(blocks),
                                              value=None, allow_custom_value=True, interactive=True,
                                              elem_id="pb_category"))
            c.add("category_hint", gr.Markdown("", elem_classes=["pb-hintline"]))
            # Section 55 b: class "prompt" lets Booru Tag Autocomplete (core selector `.prompt > label >
            # textarea`) complete tags in the Text and sub-block text boxes; nothing else gets it (the
            # one-line LoRA box renders as an <input>, which that selector never reaches).
            c.add("text", gr.Textbox(label="Text", lines=4, elem_id="pb_text", elem_classes=["prompt"]))
            # Design notes 54.7: "⚠ Creates N Forge Couple region lines", drawn by promptblocks_30_tab.js
            # (POST /promptblocks/couple_lines); no Gradio events, takes no room while empty.
            gr.HTML('<div id="pb_couple_lines" class="pb-couple-lines" role="status"></div>',
                    elem_id="pb_couple_lines_box")
            c.add("lora_box", gr.Textbox(label="LoRA", lines=1, max_lines=1, placeholder="<lora:name:0.8>",
                                         info="Added once whenever this block or one of its sub-blocks "
                                              "is used",
                                         elem_id="pb_lora"))
            # Section 48: one Civitai button per LoRA of the form, drawn by promptblocks_30_tab.js
            # (POST /promptblocks/lora_links); no Gradio events, empty while the form has no LoRA.
            gr.HTML('<div id="pb_lora_links" class="pb-lora-links" aria-label="Civitai pages of the LoRAs">'
                    '</div>', elem_id="pb_lora_links_box")

        _adetailer_tabs(c)

        with gr.Accordion("Sub-blocks", open=True, elem_id="pb_subs"):
            _sub_rows(c, blocks)
            c.add("sub_slot_hint", gr.Markdown("", elem_classes=["pb-hintline"]))
            # Design notes 54.7: the same warning per sub-block row (same JS, same request).
            gr.HTML('<div id="pb_sub_couple_lines" class="pb-couple-lines" role="status"></div>',
                    elem_id="pb_sub_couple_lines_box")

        with gr.Accordion("Random pick settings", open=False, elem_id="pb_pick_settings"):
            with gr.Row():
                c.add("weight", gr.Number(label="Weight", value=1, info="0 < weight ≤ 999, 1 = normal",
                                          elem_id="pb_weight"))
                c.add("block_slot", gr.Dropdown(label="Slot (block)", choices=subrows.slot_choices(blocks),
                                                value=None, allow_custom_value=True, interactive=True,
                                                info="optional, e.g. outfit", elem_id="pb_block_slot"))
                c.add("active", gr.Checkbox(label="Active", value=True,
                                            info="in %Category picks", elem_id="pb_active"))
            c.add("chance", gr.Markdown("", elem_classes=["pb-hintline"]))
            c.add("block_slot_hint", gr.Markdown("", elem_classes=["pb-hintline"]))
            # Section 38: applied at Generate and in the preview (engine v2, pb_core/engine.py).
            c.add("bans", gr.Textbox(label="Bans", lines=1, max_lines=1, placeholder="~happy, %PEmotion",
                                     info="Blocks (~name) or categories (%Category) that must not be used "
                                          "together with this block, comma separated.",
                                     elem_id="pb_bans"))
            c.add("bans_hint", gr.Markdown("", elem_classes=["pb-hintline"], elem_id="pb_bans_hint"))


# Section 56 step 3: the info line of the Forge Couple panel.
COUPLE_INFO = ("**On**: this block turns Forge Couple on for that Generate (Basic mode, with the settings above). "
               "**Off**: this block turns it off. **Leave**: Forge Couple's own panel decides. "
               "If your prompt already has its own Couple lines, this setting is not used.")


def _couple_panel(c):
    # Section 56 step 3 (owner decisions D2 / D5 / E3): the block's Forge Couple switch. promptblocks_30_tab.js
    # shows the accordion (class pb-couple-shown) only while the form's Category is listed in Settings ->
    # PromptBlocks "Categories with Forge Couple settings", the loaded block already has a setting, or Mode is not
    # Leave; otherwise style.css hides it (display: none). It is never hidden through Gradio (visible): the fields are
    # loaded with the block's stored setting on every form load and saved back on every save either way, so a
    # hidden panel keeps the stored value. The JS also dims the On fields (class pb-couple-not-on) while Mode is
    # not On (opacity only; values are kept). No listeners: everything is read at Save / auto-save.
    # Built in the block browser column (#pb_browser, under the Category filter), not in #pb_left: the JS Save
    # marker and the visibility re-check listen on #pb_couple_acc itself as well as on #pb_left.
    mode, direction, background, weight = couple_switch.to_form(None)
    with gr.Accordion("Forge Couple", open=False, elem_id="pb_couple_acc"):
        c.add("couple_mode", gr.Radio(label="Forge Couple when this block is used", choices=list(couple_switch.MODES),
                                      value=mode, elem_id="pb_couple_mode"))
        with gr.Row(elem_id="pb_couple_on_fields"):
            c.add("couple_direction", gr.Radio(label="Tile Direction", choices=list(couple_switch.DIRECTION_CHOICES),
                                               value=direction, elem_id="pb_couple_direction"))
            c.add("couple_background", gr.Radio(label="Global Effect",
                                                choices=list(couple_switch.BACKGROUND_CHOICES),
                                                value=background, elem_id="pb_couple_background"))
            # A Number, not a Slider: a range input snaps a hand-edited value (e.g. 0.35) to its step, which would
            # change the stored setting silently. No minimum / maximum either (Gradio would reject an out-of-range
            # value on every event with its own error); Save validates the range (couple_switch.from_form).
            c.add("couple_weight", gr.Number(label="Global Effect Weight", value=weight, step=couple.WEIGHT_STEP,
                                             info=f"{couple.WEIGHT_MIN} to {couple.WEIGHT_MAX}, Couple's default "
                                                  f"{couple.WEIGHT_DEFAULT}",
                                             elem_id="pb_couple_weight"))
        gr.Markdown(COUPLE_INFO, elem_classes=["pb-hintline"], elem_id="pb_couple_info")


def _adetailer_tabs(c):
    # Section 31a: one text per ADetailer tab (1st..4th), like ADetailer's own panel; keys ad_text_1..4
    # (groups.AD_TEXTS). Inside #pb_left, so typing sets the Save buttons' "modified" marker.
    with gr.Accordion("ADetailer", open=False, elem_id="pb_adetailer"):
        with gr.Tabs(elem_id="pb_adetailer_tabs"):
            for k, (key, label) in enumerate(zip(AD_TEXTS, adetailer.TAB_LABELS)):
                with gr.Tab(label, elem_id=f"pb_adetailer_tab_{k + 1}"):
                    c.add(key, gr.Textbox(
                        label=f"ADetailer {label}", show_label=False, lines=2,
                        placeholder=f"Added to ADetailer tab {k + 1} ({label}) when this block is used",
                        elem_id=f"pb_ad_text_{k + 1}"))


def _sub_rows(c, blocks):
    # Header line + N_SUBS rows: name, text, mode, chance, slot, move up / down (keys as in groups.py).
    with gr.Row(elem_classes=["pb-subhead"]):
        for key, title in (("name", "Name"), ("text", "Text"), ("mode", "Mode"),
                           ("chance", "%"), ("slot", "Slot")):
            sc, mw = _SUB_COLS[key]
            with gr.Column(scale=sc, min_width=mw):
                gr.Markdown(title)
        with gr.Column(scale=0, min_width=2 * _MOVE_BTN_WIDTH + 8):
            gr.Markdown("Move")
    for i in range(N_SUBS):
        with gr.Row(elem_classes=["pb-subrow"], equal_height=True):
            sc, mw = _SUB_COLS["name"]
            c.add(f"sub_name_{i}", gr.Textbox(
                label=f"Sub-block {i + 1} name", show_label=False, container=False,
                placeholder="name", scale=sc, min_width=mw,
                elem_id=f"pb_sub_name_{i}"))
            sc, mw = _SUB_COLS["text"]
            c.add(f"sub_text_{i}", gr.Textbox(
                label=f"Sub-block {i + 1} text", show_label=False, container=False,
                placeholder="text", scale=sc, min_width=mw, elem_id=f"pb_sub_text_{i}",
                elem_classes=["prompt"]))  # section 55 b
            sc, mw = _SUB_COLS["mode"]
            c.add(f"sub_mode_{i}", gr.Dropdown(
                choices=MODE_CHOICES, value=subs.NEW_ROW_MODE, label=f"Sub-block {i + 1} mode",
                show_label=False, container=False, interactive=True, filterable=False,
                scale=sc, min_width=mw, elem_id=f"pb_sub_mode_{i}"))
            sc, mw = _SUB_COLS["chance"]
            # Chance in percent, only used for Random (section 14); always visible.
            c.add(f"sub_chance_{i}", gr.Number(
                value=subs.DEFAULT_CHANCE, label=f"Sub-block {i + 1} chance (%)",
                show_label=False, container=False, precision=0,
                # No minimum / maximum here: Gradio would reject an out-of-range value
                # on EVERY event that reads the rows (also the move buttons) with its own
                # error. Save validates the range and shows our message instead.
                scale=sc, min_width=mw, elem_id=f"pb_sub_chance_{i}"))
            sc, mw = _SUB_COLS["slot"]
            c.add(f"sub_slot_{i}", gr.Dropdown(
                label=f"Sub-block {i + 1} slot", show_label=False, container=False,
                choices=subrows.slot_choices(blocks), value=None, allow_custom_value=True,
                interactive=True, scale=sc, min_width=mw, elem_id=f"pb_sub_slot_{i}"))
            c.add(f"up_btn_{i}", gr.Button("↑", size="sm", scale=0, min_width=_MOVE_BTN_WIDTH,
                                           elem_classes=["pb-move-btn"]))
            c.add(f"down_btn_{i}", gr.Button("↓", size="sm", scale=0, min_width=_MOVE_BTN_WIDTH,
                                             elem_classes=["pb-move-btn"]))


def _right_column(c, blocks):
    with gr.Column(scale=2, min_width=220, elem_id="pb_right"):
        c.add("thumb", gr.Image(label="Thumbnail", type="pil", height=200,
                                sources=["upload", "clipboard"], elem_id="pb_thumb"))
        c.add("use_last_btn", gr.Button("Use last generated image", elem_id="pb_use_last_btn"))
        _from_lora(c, blocks)
        # Section 50: four small nested accordions (closed), so opening More actions shows only their titles.
        with gr.Accordion("More actions", open=False, elem_id="pb_manage"):
            with gr.Accordion("Block", open=False, elem_id="pb_manage_block"):
                c.add("duplicate_btn", gr.Button("Duplicate", elem_id="pb_duplicate_btn"))
                gr.Markdown("Duplicate copies the form under a new name; Save creates the copy.",
                            elem_classes=["pb-hintline"])
                gr.Markdown("Rename / Delete act on the block shown as *Editing* above the form.",
                            elem_classes=["pb-hintline"])
                c.add("new_name", gr.Textbox(label="New name",
                                             info="Rename also updates ~old references in other blocks",
                                             elem_id="pb_new_name"))
                c.add("rename_btn", gr.Button("Rename block", elem_id="pb_rename_btn"))
                c.add("delete_btn", gr.Button("Delete", variant="stop", elem_id="pb_delete_btn"))
            with gr.Accordion("Category", open=False, elem_id="pb_manage_category"):
                c.add("cat_from", gr.Dropdown(label="Rename category: from", choices=category_names(blocks),
                                              value=None, interactive=True, elem_id="pb_cat_from"))
                c.add("cat_to", gr.Textbox(label="To", lines=1, max_lines=1,
                                           info="An existing category merges the two (asks first)",
                                           elem_id="pb_cat_to"))
                c.add("cat_rename_btn", gr.Button("Rename category", elem_id="pb_cat_rename_btn"))
                gr.Markdown("Also rewrites `%From` → `%To` in all texts and bans.", elem_classes=["pb-hintline"])
            with gr.Accordion("Backups", open=False, elem_id="pb_manage_backups"):
                c.add("backups_dd", gr.Dropdown(label="Backups", choices=storage.backup_choices(), value=None,
                                                interactive=True, filterable=False,
                                                info="blocks.json before each save (newest first)",
                                                elem_id="pb_backups"))
                c.add("restore_btn", gr.Button("Restore backup", elem_id="pb_restore_btn"))
                gr.Markdown("Replaces all blocks (current state backed up first; thumbnails not included).",
                            elem_classes=["pb-hintline"])
            with gr.Accordion("Check all blocks", open=False, elem_id="pb_manage_health"):
                c.add("health_btn", gr.Button("Check all blocks", elem_id="pb_health_btn"))
                gr.Markdown("Read-only check of every saved block; the report opens below the columns.",
                            elem_classes=["pb-hintline"])


def _from_lora(c, blocks):
    # Section 47 step 2: draft a new block from a LoRA file. The folder comes from lora_draft.set_source
    # (scripts/promptblocks.py); the list is built here once and again on its ↻ / the tab's Refresh.
    # Section 51: several folders; the placeholder names all of them.
    root = lora_draft.source_roots()
    choices = lora_draft.current_choices(blocks) if root else []
    with gr.Accordion("Create from LoRA", open=False, elem_id="pb_from_lora"):
        _lora_inbox(c)
        with gr.Row(elem_id="pb_lora_pick_row", equal_height=True):
            c.add("lora_pick", gr.Dropdown(label="LoRA", choices=choices, value=None, interactive=True,
                                           filterable=True, scale=4, elem_id="pb_lora_pick"))
            c.add("lora_refresh_btn", gr.Button("↻", scale=0, min_width=44, elem_id="pb_lora_refresh_btn",
                                                elem_classes=["pb-icon-btn"]))
        c.add("lora_preview", gr.HTML(lora_draft.preview_placeholder(root, len(choices)), elem_id="pb_lora_preview"))
        c.add("lora_put_btn", gr.Button("Put into form", elem_id="pb_lora_put_btn"))
        gr.Markdown("Fills the form with a NEW block drafted from the LoRA (a changed form is saved first, as with "
                    "New). Nothing is saved until you press Save.", elem_classes=["pb-hintline"])


def _inbox_gallery(group, data, visible, elem_id):
    tiles = data["tiles"][group]
    return gr.Gallery(value=[(t["image"], t["name"]) for t in tiles],
                      label=lora_inbox.gallery_label(group, len(data["view"][group])), show_label=True, columns=3,
                      height="auto", allow_preview=False, object_fit="cover", show_download_button=False,
                      show_share_button=False, interactive=False, visible=visible and bool(tiles), elem_id=elem_id)


def _lora_inbox(c):
    # Section 47 step 3: the LoRA draft inbox, above the LoRA dropdown. Building the tab is the "Forge start"
    # scan (lora_inbox.current(scan_now=True)); later scans: the tab's Refresh, the ↻ next to the dropdown (the JS
    # presses it when the tab is opened). Either the first-scan question or the inbox is visible.
    data = lora_inbox.current(scan_now=True)
    if data["error"]:
        print(("[PromptBlocks] " + data["error"]).encode("ascii", "backslashreplace").decode("ascii"))
    view = data["view"]
    with gr.Column(visible=data["baseline_needed"], elem_id="pb_lora_inbox_ask") as ask:
        c.add("lora_inbox_ask", ask)
        c.add("lora_inbox_ask_md", gr.HTML(lora_inbox.question_html(data["unclaimed"]),
                                           elem_id="pb_lora_inbox_question"))
        with gr.Row(elem_id="pb_lora_inbox_ask_row"):
            c.add("lora_inbox_add_all_btn", gr.Button(lora_inbox.ADD_ALL_LABEL, size="sm", min_width=0,
                                                      elem_id="pb_lora_inbox_add_all_btn"))
            c.add("lora_inbox_only_new_btn", gr.Button(lora_inbox.ONLY_NEW_LABEL, size="sm", min_width=0,
                                                       elem_id="pb_lora_inbox_only_new_btn"))
    with gr.Column(visible=bool(data["root"]) and not data["baseline_needed"], elem_id="pb_lora_inbox") as box:
        c.add("lora_inbox_box", box)
        c.add("lora_inbox_note", gr.HTML(lora_inbox.note_html(view, data["tiles"], len(view["drafts"])),
                                         elem_id="pb_lora_inbox_note"))
        c.add("lora_inbox_gallery", _inbox_gallery("drafts", data, True,
                                                   "pb_lora_inbox_gallery"))
        c.add("lora_noinfo_gallery", _inbox_gallery("noinfo", data, True,
                                                    "pb_lora_noinfo_gallery"))
        with gr.Row(elem_id="pb_lora_inbox_actions"):
            c.add("lora_open_next_btn", gr.Button("Open next", size="sm", min_width=0, elem_id="pb_lora_open_next_btn"))
            c.add("lora_dismiss_btn", gr.Button("Dismiss", size="sm", min_width=0, elem_id="pb_lora_dismiss_btn"))
            c.add("lora_dismiss_all_btn", gr.Button("Dismiss all shown", size="sm", min_width=0,
                                                    elem_id="pb_lora_dismiss_all_btn"))
        c.add("lora_show_dismissed", gr.Checkbox(label="Show dismissed", value=False,
                                                 elem_id="pb_lora_show_dismissed"))
        with gr.Column(visible=False, elem_id="pb_lora_dismissed_box") as dismissed_box:
            c.add("lora_dismissed_box", dismissed_box)
            c.add("lora_dismissed_gallery", _inbox_gallery("dismissed", data, False,
                                                           "pb_lora_dismissed_gallery"))
            c.add("lora_restore_btn", gr.Button("Restore", size="sm", min_width=0, elem_id="pb_lora_restore_btn"))
        # Section 47 step 3b: undo of the "only new" answer, shown only while LoRAs are ignored.
        c.add("lora_ask_again_btn", gr.Button(lora_inbox.ASK_AGAIN_LABEL, size="sm", min_width=0,
                                              visible=ui_refresh.ask_again_visible(data),
                                              elem_id="pb_lora_ask_again_btn", elem_classes=["pb-link-btn"]))
    # The rendered paths per group: a clicked tile index maps back through this.
    c.add("lora_inbox_names", gr.State({g: [t["rel"] for t in data["tiles"][g]] for g in lora_inbox.GROUPS}))


def _footer(c):
    # 4. Floating Save button (position: fixed via style.css; same handler and chain as the top
    # one). It is a child of this tab, so it is hidden together with the tab.
    c.add("save_fab", gr.Button("Save", variant="primary", scale=0, min_width=0, elem_id="pb_save_fab"))
    # Form signal for the Save buttons' "modified" marker (section 20): "clean N" / "dirty N", see
    # common.signal. Must stay in the DOM (visible=True) for the JS observer; hidden by style.css.
    c.add("form_epoch", gr.HTML('<span data-pb-form="clean 0">clean 0</span>', elem_id="pb_form_epoch"))
    # Browser-side copy of form_gen (see common._GEN). Hidden components still send their value as an
    # input.
    c.add("form_gen_seen", gr.Textbox("0", visible=False, elem_id="pb_form_gen"))
    # Initial identity meta: the value after the four row groups (the chance group follows it).
    c.add("sub_meta", gr.State(rows_to_values(subrows.rows_from_block({}))[4 * N_SUBS]))
    c.add("pending_subs", gr.State(None))
