"""Design notes section 44: `:weight` quick filter, weight / chance of GET /promptblocks/blocks, and where the
weight chart panel sits (checked in the source; the panel itself is checked by scenario_weights.py)."""

import json
import math
import os
import re

import pytest

from pb_core import api, browser, parser, storage, weights

EXT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BLOCKS = {
    "saber": {"category": "PCharacter", "text": "blonde"},                              # default
    "rin": {"category": "PCharacter", "text": "twintails", "weight": 3},
    "archer": {"category": "PCharacter", "text": "red cloak", "weight": 0.5},
    "one": {"category": "PCharacter", "text": "t", "weight": 1.0},                      # explicit default
    "sakura": {"category": "PCharacter", "text": "purple", "weight": 4, "active": False},
    "off": {"category": "PCharacter", "text": "t", "active": False},
    "beach": {"category": "Scene", "text": "sand", "weight": 2},
    "bad_text": {"category": "Broken", "text": "t", "weight": "heavy"},
    "bad_zero": {"category": "Broken", "text": "t", "weight": 0},
    "bad_bool": {"category": "Broken", "text": "t", "weight": True},
    "bad_big": {"category": "Broken", "text": "t", "weight": 5000},
    "bad_none": {"category": "Broken", "text": "t", "weight": None},
    "bad_nan": {"category": "Broken", "text": "t", "weight": float("nan")},
    "bad_list": {"category": "Broken", "text": "t", "weight": [2]},
    "nocat": {"text": "t", "weight": 2},
    "listcat": {"category": ["x"], "text": "t", "weight": 2},
    "emptycat": {"category": "", "text": "t", "weight": 2},
    "notadict": "oops",
}


def f(search, category=None, blocks=BLOCKS):
    return browser.filter_names(blocks, search, category)


# ---------- :weight ----------

def test_weight_filter_effective_weight_not_one():
    # Default, explicit 1 and every broken value count as 1; inactive blocks are listed too.
    assert f(":weight") == ["archer", "beach", "emptycat", "listcat", "nocat", "rin", "sakura"]
    assert f(":WEIGHT") == f(":weight")


@pytest.mark.parametrize("value", ["2", "heavy", 0, -1, True, False, None, float("nan"), float("inf"), 999.5, [2], {}])
def test_weight_filter_broken_values_are_one(value):
    assert f(":weight", blocks={"a": {"category": "C", "text": "t", "weight": value}}) == []


@pytest.mark.parametrize("value", [0.01, 0.5, 2, 100])
def test_weight_filter_usable_values(value):
    assert f(":weight", blocks={"a": {"category": "C", "text": "t", "weight": value}}) == ["a"]


def test_weight_filter_missing_and_non_dict():
    assert f(":weight", blocks={"a": {"category": "C", "text": "t"}, "b": 5, "c": None}) == []


def test_weight_filter_combined():
    assert f(":weight :on", "PCharacter") == ["archer", "rin"]
    assert f(":weight :off") == ["sakura"]
    assert f(":weight twin") == ["rin"]          # content term
    assert f("sa :weight", "PCharacter") == ["sakura"]
    assert f(":weight :lora") == []
    assert f(":weight", "Broken") == []


def test_weight_filter_unknown_form_is_text():
    assert browser.split_search(":weights :weight") == (["weight"], [":weights"])


# ---------- GET /promptblocks/blocks ----------

def body(blocks=BLOCKS):
    return api.blocks_response(blocks, lambda n: 7 if n == "rin" else None)


def test_response_shape():
    r = body()
    assert set(r) == {"block_symbol", "category_symbol", "name_pattern", "sub_separator", "slot_draw_separator",
                      "blocks", "couple_categories"}  # couple_categories: section 56 step 3
    assert (r["block_symbol"], r["category_symbol"], r["name_pattern"], r["sub_separator"],
            r["slot_draw_separator"]) == (parser.BLOCK_SYMBOL, parser.CATEGORY_SYMBOL, parser.NAME_PATTERN,
                                          parser.SUB_SEPARATOR, parser.SLOT_DRAW_SEPARATOR)
    assert "notadict" not in r["blocks"]
    rin = r["blocks"]["rin"]
    assert rin == {"category": "PCharacter", "text": "twintails", "active": True, "thumb_v": 7, "slot": None,
                   "subs": [], "lora": None, "weight": 3, "chance": pytest.approx(3 / 5.5)}
    assert r["blocks"]["saber"]["thumb_v"] is None


def test_response_keeps_raw_fields_and_normalises():
    blocks = {"a": {"category": "C", "text": "t", "bans": ["~b"], "adetailer": ["x"], "active": "no",
                    "slot": " outfit ", "lora": 5}}
    a = body(blocks)["blocks"]["a"]
    assert a["bans"] == ["~b"] and a["adetailer"] == ["x"]
    assert a["active"] is True and a["lora"] is None
    assert a["weight"] == 1 and a["chance"] == 1


def test_weight_is_effective():
    got = body()["blocks"]
    assert {n: b["weight"] for n, b in got.items()} == {n: weights.block_weight(BLOCKS[n]) for n in got}
    assert all(got[n]["weight"] == 1 for n in got if n.startswith("bad_"))
    assert got["sakura"]["weight"] == 4 and got["archer"]["weight"] == 0.5


def test_chances_sum_to_one_and_match_weights():
    got = body()["blocks"]
    for c in ("PCharacter", "Scene", "Broken"):
        mine = {n: b["chance"] for n, b in got.items() if b.get("category") == c and b["active"]}
        assert sum(mine.values()) == pytest.approx(1)
        assert mine == weights.chances(BLOCKS, c)
    assert all(got[n]["chance"] == pytest.approx(1 / 7) for n in got if n.startswith("bad_"))


def test_chance_zero_for_inactive_and_without_usable_category():
    got = body()["blocks"]
    for n in ("sakura", "off", "nocat", "listcat", "emptycat"):
        assert got[n]["chance"] == 0


def test_all_inactive_category_and_empty_data():
    got = body({"a": {"category": "C", "text": "t", "active": False}})["blocks"]
    assert got["a"]["chance"] == 0
    assert body({})["blocks"] == {}


def test_stored_chance_field_is_overridden():
    got = body({"a": {"category": "C", "text": "t", "chance": "x"}, "b": {"category": "C", "text": "t"}})["blocks"]
    assert got["a"]["chance"] == 0.5


def test_broken_weights_do_not_break_the_json():
    for b in body()["blocks"].values():
        assert math.isfinite(b["weight"]) and math.isfinite(b["chance"])
    json.dumps(body(), allow_nan=False)  # FastAPI refuses NaN: a NaN weight must not reach the response


def test_default_thumb_mtime_is_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path))
    (tmp_path / "a.webp").write_bytes(b"x")
    got = api.blocks_response({"a": {"text": "t"}, "b": {"text": "t"}})["blocks"]
    assert got["a"]["thumb_v"] == int(os.path.getmtime(tmp_path / "a.webp")) and got["b"]["thumb_v"] is None


# ---------- wiring in the source ----------

def read(*parts):
    with open(os.path.join(EXT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_route_uses_the_pure_function():
    # Section 49 A: api.blocks_body = blocks_response(load_blocks()) plus the unreadable-file error answer.
    assert "return api.blocks_body()" in read("scripts", "promptblocks.py")
    assert "return blocks_response(blocks, thumb_mtime)" in read("pb_core", "api.py")


def test_panel_in_the_sidebar_below_the_bulk_buttons():
    src = read("pb_core", "ui", "layout.py")
    sidebar = src[src.index("def _browser_column"):src.index("def _form_column")]
    assert sidebar.index("disable_shown_btn") < sidebar.index('elem_id="pb_weights_acc"') \
        < sidebar.index('elem_id="pb_weights"')
    assert 'gr.Accordion("Weights", open=False' in sidebar
    assert "pb_weights" not in read("pb_core", "ui", "wiring.py")


def test_js_never_inserts_html_and_is_booted():
    js = read("javascript", "promptblocks_40_weights.js")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|setInterval", js)
    assert "PB.weights.setup()" in read("javascript", "promptblocks_90_boot.js")


def test_cheat_sheet_mentions_the_filter_and_the_panel():
    text = read("pb_core", "ui", "help_text.py")
    assert "`:weight`" in text and "**Weights**" in text
