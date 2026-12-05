"""Design notes section 46: weight comparison quick filters `:weight>N` etc. in the block browser search
(pb_core.browser). The case table tests/weight_filter_cases.json is shared with the JS parser of the Weights
panel (devtools/browser/scenario_weights.py runs the same table in the browser)."""

import json
import os

import pytest

from pb_core import browser

CASES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weight_filter_cases.json")
with open(CASES_FILE, encoding="utf-8") as _fh:
    CASES = json.load(_fh)


def _want(expected):
    return None if expected is None else (expected[0], float(expected[1]))


# ---------- shared table ----------

def test_case_table_shape():
    assert CASES["terms"] and CASES["panel"] and CASES["compare"]
    ops = {">", "<", "=", ">=", "<="}
    for term, expected in CASES["terms"]:
        assert isinstance(term, str) and (expected is None or expected[0] in ops)
    for op, number, weight, result in CASES["compare"]:
        assert op in ops and isinstance(result, bool)
    # every operator is covered by an accepted term and by the compare rows
    assert {e[0] for _, e in CASES["terms"] if e} == ops
    assert {c[0] for c in CASES["compare"]} == ops


@pytest.mark.parametrize("term,expected", CASES["terms"])
def test_parse_weight_term_table(term, expected):
    assert browser.parse_weight_term(term) == _want(expected)


def panel_rule(text):
    """The Weights panel box rule written in Python (the JS parseWeightFilter must give the same answers):
    trimmed; empty = no filter; with or without the ":weight" prefix; otherwise exactly parse_weight_term."""
    t = text.strip()
    if not t:
        return "empty"
    return browser.parse_weight_term(t if t.lower().startswith(":weight") else ":weight" + t)


@pytest.mark.parametrize("text,expected", CASES["panel"])
def test_panel_rule_table(text, expected):
    assert panel_rule(text) == (expected if expected == "empty" else _want(expected))


PREFIXED = [c for c in CASES["terms"] if c[0].lower().startswith(":weight") and c[0] == c[0].strip()]


@pytest.mark.parametrize("term,expected", PREFIXED)
def test_panel_rule_takes_every_search_term(term, expected):
    # A search term with the ":weight" prefix means the same in the panel box.
    assert panel_rule(term) == _want(expected)


@pytest.mark.parametrize("op,number,weight,result", CASES["compare"])
def test_weight_matches_table(op, number, weight, result):
    assert browser.weight_matches(weight, op, float(number)) is result


def test_parse_weight_term_non_string():
    for value in (None, 5, [":weight>5"], b":weight>5"):
        assert browser.parse_weight_term(value) is None


# ---------- filter_names ----------

BLOCKS = {
    "big": {"category": "C", "text": "huge sword", "weight": 10},
    "five": {"category": "C", "text": "t", "weight": 5},
    "two": {"category": "D", "text": "t", "weight": 2},
    "plain": {"category": "C", "text": "sword", "weight": 1},
    "missing": {"category": "C", "text": "t"},
    "half": {"category": "C", "text": "t", "weight": 0.5},
    "quarter": {"category": "D", "text": "t", "weight": 0.25},
    "offheavy": {"category": "C", "text": "sword", "weight": 8, "active": False},
    "offlight": {"category": "C", "text": "t", "weight": 0.5, "active": False},
    "bad_text": {"category": "C", "text": "t", "weight": "heavy"},
    "bad_zero": {"category": "C", "text": "t", "weight": 0},
    "bad_big": {"category": "C", "text": "t", "weight": 5000},
    "bad_none": {"category": "C", "text": "t", "weight": None},
    "bad_bool": {"category": "C", "text": "t", "weight": True},
    "notadict": "oops",
}
ONES = ["bad_big", "bad_bool", "bad_none", "bad_text", "bad_zero", "missing", "plain"]


def f(search, category=None, blocks=BLOCKS):
    return browser.filter_names(blocks, search, category)


def test_every_operator():
    assert f(":weight>5") == ["big", "offheavy"]
    assert f(":weight>=5") == ["big", "five", "offheavy"]
    assert f(":weight<0.5") == ["quarter"]
    assert f(":weight<=0.5") == ["half", "offlight", "quarter"]
    assert f(":weight=2") == ["two"]


def test_decimals():
    assert f(":weight=0.5") == ["half", "offlight"]
    assert f(":weight=.5") == ["half", "offlight"]
    assert f(":weight>0.25") == sorted(n for n in BLOCKS if n not in ("quarter", "notadict"))
    assert f(":weight<1.5") == sorted(ONES + ["half", "offlight", "quarter"])


def test_boundary_on_weight_one():
    # Missing and broken weights count as 1 (weights.block_weight).
    assert f(":weight=1") == ONES
    assert f(":weight>=1") == sorted(ONES + ["big", "five", "offheavy", "two"])
    assert f(":weight>1") == ["big", "five", "offheavy", "two"]
    assert f(":weight<=1") == sorted(ONES + ["half", "offlight", "quarter"])
    assert f(":weight<1") == ["half", "offlight", "quarter"]


def test_inactive_blocks_compared_too():
    assert "offheavy" in f(":weight>7") and "offlight" in f(":weight<1")


def test_non_dict_entries_never_pass():
    assert "notadict" not in f(":weight>=0")
    assert f(":weight>=0") == sorted(n for n in BLOCKS if n != "notadict")


def test_combined_with_off_on_words_and_category():
    assert f(":weight>1 :off") == ["offheavy"]
    assert f(":weight>1 :on") == ["big", "five", "two"]
    assert f(":weight<1 :inactive") == ["offlight"]
    assert f(":weight>1 sword") == ["big", "offheavy"]      # content matches, sorted
    assert f("sword :weight>=1") == ["big", "offheavy", "plain"]
    assert f(":weight>1", "C") == ["big", "five", "offheavy"]
    assert f(":weight>1 :weight<6") == ["five", "two"]      # two comparisons: AND
    assert f(":weight>1 :weight") == ["big", "five", "offheavy", "two"]
    assert f(":weight>5 :weight<5") == []


def test_case_insensitive():
    assert f(":WEIGHT>5") == f(":weight>5") == f(":Weight>5")


@pytest.mark.parametrize("term", [":weight>abc", ":weight>", ":weight>>2", ":weight>-1", ":weight=>2", ":weight>1e2"])
def test_malformed_term_is_plain_text(term):
    keys, terms = browser.split_search(term)
    assert keys == [] and terms == [term]
    assert f(term) == []                                     # no name / content contains it
    blocks = {"note": {"category": "C", "text": "see %s here" % term}}
    assert f(term, blocks=blocks) == ["note"]                # searched as text, never an error


def test_bare_weight_unchanged():
    assert browser.split_search(":weight") == (["weight"], [])
    assert f(":weight") == ["big", "five", "half", "offheavy", "offlight", "quarter", "two"]


def test_split_search_keys():
    keys, terms = browser.split_search(":weight>=0.5 :off :WEIGHT>=.5 word :weight")
    assert keys == [("weight", ">=", 0.5), "off", "weight"] and terms == ["word"]


def test_shown_names_uses_comparisons(tmp_path):
    # Enable / Disable shown act on the same result as the gallery (shown_names -> filter_names).
    path = lambda n: str(tmp_path / ("%s.webp" % n))
    assert browser.shown_names(BLOCKS, ":weight>1 :on", "C", path) == ["big", "five"]
    gal = browser.build_gallery({k: v for k, v in BLOCKS.items() if k in ("big", "five", "plain")},
                                ":weight>=5", None, path, str(tmp_path / "tiles"))
    assert gal["names"] == ["big", "five"]
