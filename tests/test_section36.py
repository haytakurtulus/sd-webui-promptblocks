"""Design notes section 36: new rows start as subs.NEW_ROW_MODE (A; Random in 36, Include again since 37 A), "Set sub-blocks of shown blocks" (B,
removed in section 50), up to 6 sub-blocks per block (C)."""

import random

import pytest

from pb_core import formsave, guard, health, parser, storage, subrows, subs

N = subrows.ROW_COUNT
NF = len(subrows.FORM_FIELDS)


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def idx(field):
    return subrows.FORM_FIELDS.index(field)


def row(group, i):
    # Flat index of row i in group 0 names, 1 texts, 2 modes, 3 slots, 5 chances (4 = the meta value).
    return NF + group * N + i if group < 4 else NF + 4 * N + 1 + i


def blank():
    return subrows.form_values(subrows.blank_form(), with_chance=True)


def put(values, pairs):
    values = list(values)
    for i, v in pairs:
        values[i] = v
    return values


# ---------------------------------------------------------------- A. new rows start as NEW_ROW_MODE

NEW = subs.NEW_ROW_MODE
# A stored mode that differs from the blank-row mode.
OTHER = "exclude" if NEW != "exclude" else "random"


def test_constants_split():
    assert subs.DEFAULT_MODE == "include"
    assert subs.NEW_ROW_MODE in subs.MODES


def test_blank_rows_and_new_form_show_new_row_mode():
    assert subrows.empty_row()["mode"] == NEW
    assert subrows.empty_row()["chance"] == subs.DEFAULT_CHANCE
    assert [r["mode"] for r in subrows.blank_form()["rows"]] == [NEW] * N
    values = blank()
    assert values[row(2, 0):row(2, 0) + N] == [NEW] * N
    # Padding rows of a loaded block are blank rows too.
    rows = subrows.rows_from_block({"text": "x", "subs": [{"name": "a", "text": "A", "mode": OTHER}]})
    assert [r["mode"] for r in rows] == [OTHER] + [NEW] * (N - 1)


def test_fresh_new_form_is_not_modified():
    assert not guard.is_modified({}, None, blank())
    assert not guard.is_modified({"x": {"category": "C", "text": "x"}}, None, blank())
    assert not guard.is_dirty(None, blank())
    # A blank row whose mode dropdown was changed is still an empty row: not modified.
    assert not guard.is_modified({}, None, put(blank(), [(row(2, 0), OTHER)]))


def test_loaded_block_with_blank_rows_is_not_modified():
    blocks = {"saber": {"category": "C", "text": "t",
                        "subs": [{"name": "armor", "text": "A", "mode": "include"}]}}
    values = subrows.form_values(subrows.block_form(blocks, "saber"), with_chance=True)
    assert not guard.is_modified(blocks, "saber", values)


def test_filled_blank_row_saves_as_new_row_mode():
    values = put(blank(), [(idx("name"), "zz"), (idx("category"), "C"), (idx("text"), "t"),
                           (row(0, 0), "hat"), (row(1, 0), "red hat")])
    plan = formsave.plan_form_save({}, values, None)
    assert plan["error"] is None
    assert plan["blocks"]["zz"]["subs"] == [{"name": "hat", "text": "red hat", "mode": NEW, "slot": None}]
    # Reloading the saved block gives an unmodified form.
    reloaded = subrows.form_values(subrows.block_form(plan["blocks"], "zz"), with_chance=True)
    assert not guard.is_modified(plan["blocks"], "zz", reloaded)


def test_stored_sub_without_mode_still_include():
    block = {"text": "t", "subs": [{"name": "a", "text": "A"}, {"name": "b", "text": "B", "mode": "bogus"}]}
    assert [s["mode"] for s in subs.normalize_subs(block)] == ["include", "include"]
    assert [r["mode"] for r in subrows.rows_from_block(block)][:2] == ["include", "include"]
    # Expansion: both are always added.
    assert parser.expand("~p", {"p": dict(block, category="C")}, random.Random(0)) == "t, A, B"


def test_stored_sub_without_mode_loaded_form_not_modified():
    blocks = {"p": {"category": "C", "text": "t", "subs": [{"name": "a", "text": "A"}]}}
    values = subrows.form_values(subrows.block_form(blocks, "p"), with_chance=True)
    assert values[row(2, 0)] == "include"
    assert not guard.is_modified(blocks, "p", values)


# ---------------------------------------------------------------- C. up to 6 sub-blocks

def six_values(name="six", n=6):
    pairs = [(idx("name"), name), (idx("category"), "C"), (idx("text"), "base")]
    for i in range(n):
        pairs += [(row(0, i), f"s{i}"), (row(1, i), f"T{i}"), (row(2, i), "include")]
    return put(blank(), pairs)


def test_row_count_follows_max_subs():
    assert subs.MAX_SUBS == 6 and subrows.ROW_COUNT == 6
    assert len(subrows.blank_form()["rows"]) == 6


def test_block_with_six_subs_saves_and_expands(tmp_path):
    plan = formsave.plan_form_save({}, six_values(), None)
    assert plan["error"] is None
    storage.save_blocks(plan["blocks"])
    blocks = storage.load_blocks()
    assert subs.sub_names(blocks["six"]) == [f"s{i}" for i in range(6)]
    # expand: all six Include sub-blocks after the text; each one callable directly.
    trace = []
    assert parser.expand("~six", blocks, random.Random(0), trace=trace) == "base, " + ", ".join(
        f"T{i}" for i in range(6))
    assert trace == [("six", f"s{i}") for i in range(6)]  # preview's "subs_picked"
    for i in range(6):
        assert parser.expand(f"~six.s{i}", blocks, random.Random(0)) == f"T{i}"
    assert parser.find_unknown(parser.expand("~six.s5", blocks, random.Random(0))) == []
    # popup data (GET /promptblocks/blocks): all six sub-blocks.
    assert [s["name"] for s in subrows.api_block_slots(blocks["six"])["subs"]] == [f"s{i}" for i in range(6)]
    # The loaded form shows all six rows and is not modified.
    values = subrows.form_values(subrows.block_form(blocks, "six"), with_chance=True)
    assert values[row(0, 0):row(0, 0) + 6] == [f"s{i}" for i in range(6)]
    assert not guard.is_modified(blocks, "six", values)
    # Health: no "dropped" finding for six sub-blocks.
    assert not [f for f in health.report(blocks) if "dropped" in (f.get("detail") or "")]


def test_seventh_sub_block_rejected():
    rows = [{"name": f"s{i}", "text": "t", "mode": "random"} for i in range(7)]
    cleaned, err = subs.validate_subs(rows)
    assert cleaned is None and err == "A block can have at most 6 sub-blocks."


def test_old_data_with_four_subs_unchanged():
    block = {"category": "C", "text": "t", "subs": [{"name": f"s{i}", "text": f"T{i}", "mode": "include"}
                                                    for i in range(4)]}
    assert subs.sub_names(block) == ["s0", "s1", "s2", "s3"]
    values = subrows.form_values(subrows.block_form({"b": block}, "b"), with_chance=True)
    assert not guard.is_modified({"b": block}, "b", values)
    plan = formsave.plan_form_save({"b": block}, values, "b")
    assert plan["error"] is None
    assert subs.normalize_subs(plan["blocks"]["b"]) == subs.normalize_subs(block)
