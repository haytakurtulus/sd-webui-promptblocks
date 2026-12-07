"""Design notes section 37: new rows start as Include again (A). Part B ("All Include | All Exclude | All Random")
was removed in section 50. Part C (row classes) is CSS + JS and is checked by devtools/browser/scenario_sub_rows.py."""

import pytest

from pb_core import formsave, guard, storage, subrows, subs

N = subrows.ROW_COUNT
NF = len(subrows.FORM_FIELDS)


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


BLOCKS = {
    "saber": {"category": "C", "text": "1girl, saber",
              "subs": [{"name": "armor", "text": "ARMOR", "mode": "include", "slot": "outfit"},
                       {"name": "dress", "text": "DRESS", "mode": "random", "chance": 30},
                       {"name": "hat", "text": "HAT", "mode": "exclude"}]},
}


def group(values, g):
    # Row group g of flat form values: 0 names, 1 texts, 2 modes (with_chance layout).
    return list(values[NF + g * N:NF + (g + 1) * N])


# ---------------------------------------------------------------- A. new rows start as Include

def test_new_row_mode_is_include_again():
    assert subs.NEW_ROW_MODE == "include"
    assert subs.DEFAULT_MODE == "include"
    assert subrows.empty_row()["mode"] == "include"


def test_new_form_shows_include_in_all_rows():
    values = subrows.form_values(subrows.blank_form(), with_chance=True)
    assert group(values, 2) == ["include"] * N
    assert [r["mode"] for r in subrows.blank_form()["rows"]] == ["include"] * N


def test_fresh_new_form_is_not_modified():
    values = subrows.form_values(subrows.blank_form(), with_chance=True)
    assert not guard.is_modified({}, None, values)
    assert not guard.is_modified(BLOCKS, None, values)
    assert not guard.is_dirty(guard.blank_snapshot(), values)


def test_filled_new_row_saves_as_include():
    values = subrows.form_values(subrows.blank_form(), with_chance=True)
    values[subrows.FORM_FIELDS.index("name")] = "zz"
    values[subrows.FORM_FIELDS.index("category")] = "C"
    values[subrows.FORM_FIELDS.index("text")] = "t"
    values[NF] = "hat"
    values[NF + N] = "red hat"
    plan = formsave.plan_form_save({}, values, None)
    assert plan["error"] is None
    assert plan["blocks"]["zz"]["subs"] == [{"name": "hat", "text": "red hat", "mode": "include", "slot": None}]
