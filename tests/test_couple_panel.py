"""Section 56 step 3: the management tab's "Forge Couple" panel - form load / save (subrows, formsave, guard),
the hidden-panel trap (docs/s56-gemini-review.md section 5), Duplicate, health, the Settings list and the GET
/promptblocks/blocks key. Pure modules only (pb_core.ui imports gradio: checked in its source text)."""
import copy
import os

import pytest

from pb_core import api, couple_switch, formsave, guard, health, lora_draft, subrows

EXT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ON = {"enable": True, "direction": "vertical", "background": "first", "background_weight": 0.7}
OFF = {"enable": False}

BLOCKS = {
    # A pose in a category that is NOT in the Settings list, with a stored setting (panel shown by E3 rule 2).
    "duo": {"category": "PPose", "text": "2girls, hugging\n%PChar\n%PChar", "couple": ON},
    "solo": {"category": "PPose", "text": "1girl, standing", "couple": OFF},
    "plain": {"category": "PPose", "text": "sitting"},
    "rin": {"category": "PChar", "text": "rin"},
    "saber": {"category": "PChar", "text": "saber"},
}


def read(*parts):
    with open(os.path.join(EXT, *parts), encoding="utf-8") as f:
        return f.read()


def form_of(blocks, name):
    return subrows.form_values(subrows.block_form(blocks, name), with_chance=True)


def blank_values():
    return subrows.form_values(subrows.blank_form(), with_chance=True)


def setf(values, **fields):
    values = list(values)
    for k, v in fields.items():
        values[subrows.FORM_FIELDS.index(k)] = v
    return values


def couple_fields(values):
    return [values[subrows.FORM_FIELDS.index(f)] for f in subrows.COUPLE_FIELDS]


# ---------------------------------------------------------------- form layout / load paths

def test_form_fields_end_with_the_couple_panel():
    assert subrows.COUPLE_FIELDS == ("couple_mode", "couple_direction", "couple_background", "couple_weight")
    assert subrows.FORM_FIELDS[-4:] == subrows.COUPLE_FIELDS


def test_blank_form_is_leave_with_couple_defaults():
    assert couple_fields(blank_values()) == ["Leave", "Horizontal", "None", 0.5]


@pytest.mark.parametrize("name, want", [
    ("duo", ["On", "Vertical", "First Line", 0.7]),
    ("solo", ["Off", "Horizontal", "None", 0.5]),
    ("plain", ["Leave", "Horizontal", "None", 0.5]),
])
def test_block_form_loads_the_stored_setting(name, want):
    assert couple_fields(form_of(BLOCKS, name)) == want


def test_block_form_of_an_unreadable_setting_is_leave():
    blocks = {"x": {"category": "PPose", "text": "t", "couple": {"enable": "yes"}}}
    assert couple_fields(form_of(blocks, "x")) == ["Leave", "Horizontal", "None", 0.5]


def test_lora_draft_form_is_leave():
    form = lora_draft.draft_form({"name": "A", "category": "PChar", "text": "t"})
    assert [form[f] for f in subrows.COUPLE_FIELDS] == ["Leave", "Horizontal", "None", 0.5]


# ---------------------------------------------------------------- save (button and auto-save share plan_form_save)

@pytest.mark.parametrize("confirm", [True, False])
@pytest.mark.parametrize("fields, stored", [
    ({"couple_mode": "On", "couple_direction": "Vertical", "couple_background": "Last Line", "couple_weight": 0.3},
     {"enable": True, "direction": "vertical", "background": "last", "background_weight": 0.3}),
    ({"couple_mode": "On", "couple_direction": "Horizontal", "couple_background": "None", "couple_weight": 0.5},
     {"enable": True, "direction": "horizontal", "background": None, "background_weight": 0.5}),
    ({"couple_mode": "Off", "couple_direction": "Vertical", "couple_weight": 0.9}, {"enable": False}),
])
def test_form_values_round_trip_through_plan_form_save(confirm, fields, stored):
    blocks = copy.deepcopy(BLOCKS)
    plan = formsave.plan_form_save(blocks, setf(form_of(blocks, "plain"), **fields), "plain", confirm=confirm)
    assert plan["error"] is None
    assert plan["blocks"]["plain"]["couple"] == stored
    # Loading the saved block gives the form back (Off / Leave: Couple's defaults in the On fields), and the
    # form is not modified any more.
    again = form_of(plan["blocks"], "plain")
    assert couple_switch.from_form(*couple_fields(again)) == (stored, None)
    assert not guard.is_modified(plan["blocks"], "plain", again)


def test_leave_removes_the_key_and_keeps_the_old_json_shape():
    blocks = copy.deepcopy(BLOCKS)
    plan = formsave.plan_form_save(blocks, setf(form_of(blocks, "duo"), couple_mode="Leave"), "duo")
    assert plan["error"] is None and "couple" not in plan["blocks"]["duo"]
    plan = formsave.plan_form_save(blocks, form_of(blocks, "plain"), "plain")
    assert plan["blocks"]["plain"] == BLOCKS["plain"]


@pytest.mark.parametrize("confirm", [True, False])
@pytest.mark.parametrize("fields", [
    {"couple_mode": "On", "couple_weight": 1.5},
    {"couple_mode": "On", "couple_weight": None},
    {"couple_mode": "On", "couple_direction": "Diagonal"},
    {"couple_mode": "On", "couple_background": "Middle"},
    {"couple_mode": "Sometimes"},
])
def test_from_form_error_refuses_the_save(confirm, fields):
    blocks = copy.deepcopy(BLOCKS)
    values = setf(form_of(blocks, "plain"), **fields)
    plan = formsave.plan_form_save(blocks, values, "plain", confirm=confirm)
    assert plan["error"] and plan["error"].startswith("Not saved: Forge Couple")
    assert plan["blocks"] is None
    # The auto-save of a block switch refuses the switch, like other field errors.
    assert guard.is_modified(blocks, "plain", values)
    assert guard.switch_action(False, True, plan["error"]) == "refuse"


def test_hidden_on_fields_of_leave_or_off_are_not_validated():
    blocks = copy.deepcopy(BLOCKS)
    for mode in ("Leave", "Off"):
        values = setf(form_of(blocks, "plain"), couple_mode=mode, couple_weight=7, couple_direction="?")
        assert formsave.plan_form_save(blocks, values, "plain")["error"] is None


# ---------------------------------------------------------------- the hidden-panel trap (review section 5)

@pytest.mark.parametrize("name", ["duo", "solo"])
@pytest.mark.parametrize("confirm", [True, False])
def test_hidden_panel_keeps_the_stored_value(name, confirm):
    # PPose is not in the Settings list; if the JS hid the panel, its fields were still loaded and are sent
    # with every save (hidden components still send values): an edit elsewhere keeps the setting exactly.
    assert not couple_switch.panel_shown("PPose", ["PPoseCouple"], None, "Leave")
    blocks = copy.deepcopy(BLOCKS)
    values = setf(form_of(blocks, name), text="edited text")
    plan = formsave.plan_form_save(blocks, values, name, confirm=confirm)
    assert plan["error"] is None
    assert plan["blocks"][name]["couple"] == BLOCKS[name]["couple"]
    assert plan["blocks"][name]["text"] == "edited text"


def test_hidden_panel_unchanged_form_is_not_modified():
    for name in BLOCKS:
        assert not guard.is_modified(BLOCKS, name, form_of(BLOCKS, name)), name


def test_category_moved_out_of_the_list_keeps_the_setting():
    blocks = copy.deepcopy(BLOCKS)
    plan = formsave.plan_form_save(blocks, setf(form_of(blocks, "duo"), category="Other"), "duo")
    assert plan["blocks"]["duo"]["couple"] == ON


# ---------------------------------------------------------------- Duplicate / save under a new Name

@pytest.mark.parametrize("confirm", [True, False])
def test_duplicate_carries_the_setting(confirm):
    # tools.on_duplicate leaves every form field as it is, sets Name to <name>_copy and loaded_block None.
    blocks = copy.deepcopy(BLOCKS)
    copy_name = subrows.duplicate_name("duo", blocks)
    values = setf(form_of(blocks, "duo"), name=copy_name)
    assert guard.is_modified(blocks, None, values)  # a new form: the switch auto-saves it
    plan = formsave.plan_form_save(blocks, values, None, confirm=confirm)
    assert plan["error"] is None
    assert plan["blocks"][copy_name]["couple"] == ON
    assert plan["blocks"]["duo"] == BLOCKS["duo"]


def test_new_name_typed_over_the_loaded_block_carries_the_setting():
    blocks = copy.deepcopy(BLOCKS)
    plan = formsave.plan_form_save(blocks, setf(form_of(blocks, "solo"), name="solo2"), "solo")
    assert plan["blocks"]["solo2"]["couple"] == OFF


# ---------------------------------------------------------------- guard snapshot

def test_snapshot_includes_the_couple_setting():
    snap = guard.form_snapshot(form_of(BLOCKS, "duo"))
    assert snap["couple"] == ON
    assert guard.form_snapshot(form_of(BLOCKS, "plain"))["couple"] is None
    assert guard.blank_snapshot()["couple"] is None


@pytest.mark.parametrize("name, fields, modified", [
    ("plain", {"couple_mode": "On"}, True),
    ("plain", {"couple_mode": "Off"}, True),
    ("duo", {"couple_mode": "Leave"}, True),
    ("duo", {"couple_direction": "Horizontal"}, True),
    ("duo", {"couple_background": "None"}, True),
    ("duo", {"couple_weight": 0.8}, True),
    ("duo", {"couple_weight": 0.70}, False),        # same number
    ("duo", {"couple_weight": "0.7"}, False),       # numeric text, same value
    ("duo", {"couple_weight": 3}, True),            # invalid: modified, Save reports it
    ("plain", {"couple_direction": "Vertical", "couple_weight": 0.2}, False),  # hidden On fields of Leave
    ("solo", {"couple_background": "Last Line"}, False),                         # hidden On fields of Off
])
def test_modified_marker_sees_the_couple_fields(name, fields, modified):
    assert guard.is_modified(BLOCKS, name, setf(form_of(BLOCKS, name), **fields)) is modified


def test_blank_form_with_a_mode_is_modified():
    assert not guard.is_modified(BLOCKS, None, blank_values())
    assert guard.is_modified(BLOCKS, None, setf(blank_values(), couple_mode="Off"))


# ---------------------------------------------------------------- health

def test_health_reports_an_unreadable_setting():
    blocks = {"x": {"category": "PPose", "text": "t", "couple": {"enable": True, "direction": "up"}}}
    found = [f for f in health.report(blocks) if f["kind"] == "ignored_value"]
    assert len(found) == 1 and found[0]["block"] == "x"
    assert "couple" in found[0]["detail"] and "Leave" in found[0]["detail"]


@pytest.mark.parametrize("value", ["on", 1, None, [], {"enable": "true"}])
def test_health_any_unreadable_couple_value(value):
    blocks = {"x": {"category": "PPose", "text": "t", "couple": value}}
    assert [f["kind"] for f in health.report(blocks)] == ["ignored_value"]


def test_health_readable_setting_in_an_unlisted_category_is_fine():
    assert health.report(BLOCKS) == []


# ---------------------------------------------------------------- the Settings list and the panel rule

@pytest.mark.parametrize("text, want", [
    ("", []),
    ("   ", []),
    (None, []),
    (5, []),
    ("PPoseCouple", ["PPoseCouple"]),
    (" PPoseCouple , PDuo,,PPoseCouple ", ["PPoseCouple", "PDuo"]),
    ("%PPoseCouple, % PDuo", ["PPoseCouple", "PDuo"]),
    ("ppose, PPose", ["ppose", "PPose"]),  # case-sensitive, like categories
])
def test_parse_categories(text, want):
    assert couple_switch.parse_categories(text) == want


@pytest.mark.parametrize("category, cats, stored, mode, shown", [
    ("PPoseCouple", ["PPoseCouple"], None, "Leave", True),
    (" PPoseCouple ", ["PPoseCouple"], None, "Leave", True),
    ("PChar", ["PPoseCouple"], None, "Leave", False),       # outfit / character blocks show nothing
    ("PChar", [], None, "Leave", False),                    # empty setting: no panel
    (None, ["PPoseCouple"], None, "Leave", False),
    ("PPose", [], ON, "On", True),                          # stored setting (E3)
    ("PPose", [], OFF, "Leave", True),                      # stored setting, Mode just set to Leave
    ("PPose", [], {"enable": "x"}, "Leave", False),         # unreadable = Leave
    ("PPose", [], None, "On", True),                        # a value the user set is never hidden
    ("PPose", [], None, "Off", True),
])
def test_panel_shown(category, cats, stored, mode, shown):
    assert couple_switch.panel_shown(category, cats, stored, mode) is shown


# ---------------------------------------------------------------- GET /promptblocks/blocks key

def test_blocks_response_has_the_couple_categories(monkeypatch):
    monkeypatch.setattr(api, "_couple_categories_source", None)
    assert api.blocks_response({}, lambda n: None)["couple_categories"] == []
    monkeypatch.setattr(api, "_couple_categories_source", lambda: couple_switch.parse_categories("A, B"))
    assert api.blocks_response({}, lambda n: None)["couple_categories"] == ["A", "B"]
    calls = []
    api.set_couple_categories_source(lambda: calls.append(1) or ["C"])
    try:
        api.blocks_response({}, lambda n: None)
        api.blocks_response({}, lambda n: None)
        assert calls == [1, 1]  # read on every request (no restart)
    finally:
        api.set_couple_categories_source(None)


@pytest.mark.parametrize("source", [lambda: 1 / 0, lambda: "PPose", lambda: None, "notcallable",
                                    lambda: ["A", 3, None]])
def test_couple_categories_never_raises(monkeypatch, source):
    monkeypatch.setattr(api, "_couple_categories_source", source)
    got = api.couple_categories()
    assert isinstance(got, list) and all(isinstance(c, str) for c in got)


def test_blocks_body_of_a_broken_file_still_has_the_key(monkeypatch):
    from pb_core import storage

    def broken():
        raise storage.BlocksFileError("bad")
    monkeypatch.setattr(api, "_couple_categories_source", lambda: ["X"])
    body = api.blocks_body(load=broken, thumb_mtime=lambda n: None)
    assert body["couple_categories"] == ["X"] and body["error"] == "bad"


def test_parse_categories_reads_the_stored_list():
    assert couple_switch.parse_categories(["PCouple", " %PPose ", "", "PCouple", 3, None]) == ["PCouple", "PPose"]
    assert couple_switch.parse_categories([]) == []
    assert couple_switch.parse_categories(couple_switch.parse_categories("B, A")) == ["B", "A"]


def test_category_choices():
    blocks = {"a": {"category": "PPose"}, "b": {"category": "PCouple"}, "c": {"category": "PPose"},
              "d": {"category": ""}, "e": {}, "f": "broken", "g": {"category": 5}}
    assert couple_switch.category_choices(blocks) == ["PCouple", "PPose"]
    # A stored category without blocks (renamed, deleted) stays a valid choice; the old text form works too.
    assert couple_switch.category_choices(blocks, ["Gone", "PPose"]) == ["Gone", "PCouple", "PPose"]
    assert couple_switch.category_choices(None, "X, Y") == ["X", "Y"]


# ---------------------------------------------------------------- source checks (gradio / WebUI modules)

def test_script_registers_the_setting_and_the_source():
    src = read("scripts", "promptblocks.py")
    assert 'COUPLE_CATEGORIES_OPTION = "promptblocks_couple_categories"' in src
    assert "Categories with Forge Couple settings" in src
    assert "api.set_couple_categories_source(couple_categories)" in src
    assert "couple_switch.parse_categories(getattr(shared.opts, COUPLE_CATEGORIES_OPTION" in src
    # A multi-select list with (label, value) choices; old comma texts are converted before it is registered.
    assert 'OptionInfo([], "Categories with Forge Couple settings", ui_components.DropdownMulti' in src
    assert "[(n, n) for n in couple_switch.category_choices(" in src
    assert src.index("shared.opts.data[COUPLE_CATEGORIES_OPTION] = ") < src.index('OptionInfo([], "Categories with')
    # The ADetailer sort setting is named where Couple is switched on.
    assert "Sort bounding boxes by to" in src and "couple.AD_SORT_LEFT_TO_RIGHT" in src


def test_layout_panel_is_never_gradio_hidden_and_in_the_form_lists():
    layout = read("pb_core", "ui", "layout.py")
    assert 'gr.Accordion("Forge Couple", open=False, elem_id="pb_couple_acc")' in layout
    start = layout.index("def _couple_panel")
    body = layout[start:layout.index("\ndef ", start + 1)]
    assert "visible=" not in body
    for key in subrows.COUPLE_FIELDS:
        assert 'c.add("%s"' % key in body
    groups = read("pb_core", "ui", "groups.py")
    assert "COUPLE_INPUTS = list(subrows.COUPLE_FIELDS)" in groups
    assert '+ ["bans"] + COUPLE_INPUTS)' in groups
    # No new listeners on the block-switch path.
    assert "couple" not in read("pb_core", "ui", "wiring.py")


def _function_body(src, name):
    start = src.index("def %s(" % name)
    return src[start:src.index("\ndef ", start + 1)]


def test_layout_panel_sits_in_the_browser_column_after_the_category_filter():
    layout = read("pb_core", "ui", "layout.py")
    browser_col = _function_body(layout, "_browser_column")
    i_filter = browser_col.index('c.add("cat_filter"')
    i_panel = browser_col.index("_couple_panel(c)")
    i_gallery = browser_col.index('c.add("gallery"')
    assert i_filter < i_panel < i_gallery
    # Exactly one call, and none left in the form column.
    assert layout.count("        _couple_panel(c)\n") == 1
    assert "_couple_panel(" not in _function_body(layout, "_form_column")


def test_js_save_marker_and_panel_sync_listen_on_the_panel_too():
    js = read("javascript", "promptblocks_30_tab.js")
    dirty = js[js.index("function setupDirtyMarker"):js.index("function syncSubRows")]
    assert 'querySelector("#pb_couple_acc")' in dirty
    assert "[left, couple]" in dirty
    # Never the whole browser column (search / filter / gallery are not form edits).
    assert "#pb_browser" not in dirty
    setup = js[js.index("function setupCouplePanel"):]
    setup = setup[:setup.index("\n    }\n")]
    assert "for (const root of [left, acc])" in setup
    assert "#pb_browser" not in setup


def test_js_and_css_follow_the_panel_rule():
    js = read("javascript", "promptblocks_30_tab.js")
    for s in ("#pb_couple_acc", "couple_categories", "pb-couple-shown", "pb-couple-not-on", "#pb_couple_mode",
              'COUPLE_MODE_LEAVE = "%s"' % couple_switch.MODE_LEAVE, 'COUPLE_MODE_ON = "%s"' % couple_switch.MODE_ON,
              "setupCouplePanel();"):
        assert s in js
    css = read("style.css")
    assert "#pb_couple_acc:not(.pb-couple-shown)" in css
    assert "#pb_couple_acc.pb-couple-not-on #pb_couple_on_fields" in css


def test_help_text_and_readme():
    text = read("pb_core", "ui", "help_text.py")
    for s in ("**Forge Couple**", "Categories with", "Forge Couple settings", "PPoseCouple", "first image",
              "Couple lines"):
        assert s in text
    assert "Categories with Forge Couple settings" in read("README.md")
