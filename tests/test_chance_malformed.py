"""%Category?NN parsing, design notes 54.3 / O8 (section 54 step 4): ?0 is a valid chance token that is
always lost at Generate (and expands without a roll in the check / health path); a malformed suffix
(?05, ?00, ?150, ?30.5, ?30x, ...) leaves the whole token untouched at every depth, with a preview warning."""
import copy
import json

import pytest

from pb_core import (adetailer, bulk, chance, engine, expansion, health, parser, picks, preview, storage,
                     suggest)

BLOCKS = {
    "maid": {"category": "POutfit", "text": "maid dress", "slot": "Outfit", "lora": "<lora:maid:1>",
             "adetailer": ["maid face", "", "", ""]},
    "suit": {"category": "POutfit", "text": "suit", "slot": "Outfit", "lora": "<lora:suit:1>"},
    "hat": {"category": "PHat", "text": "hat"},
    "off": {"category": "POff", "text": "off", "active": False},
    "rin": {"category": "PChar", "text": "rin", "subs": [
        {"name": "coat", "text": "own coat", "mode": "include", "slot": "Outfit"}]},
    "nun": {"category": "PChar", "text": "nun", "bans": ["%POutfit"]},
    "zero": {"category": "PWrap", "text": "%PHat?0, y"},
}
SHARED = ("maid dress", "suit")
MALFORMED = ["%POutfit?05", "%POutfit?00", "%POutfit?150", "%POutfit?30.5", "%POutfit?30x", "%POutfit?100.0",
             "%POutfit?3_"]
SEEDS = range(40)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    # Never touch the real data folder (blocks are passed in, but keep storage away anyway).
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def blocks_with(**extra):
    return {**copy.deepcopy(BLOCKS), **extra}


def run(prompt, blocks=BLOCKS, seed=0, **kw):
    pk, us, ce, ev = [], [], [], []
    out = engine.expand(prompt, blocks, seed, picks=pk, uses=us, chance_events=ce, ban_events=ev, **kw)
    return out, pk, us, ce, ev


def decided(prompt, blocks=BLOCKS, seed=0, **kw):
    out = {}
    engine.expand(prompt, blocks, seed, decisions_out=out, **kw)
    return out["decided"]


def load(blocks):
    return lambda: json.loads(json.dumps(blocks))


# ---------------------------------------------------------------- ?0

def test_zero_never_expands_with_bans_on():
    for s in range(200):
        assert engine.expand("x, %PHat?0", BLOCKS, s) == "x"
        assert engine.expand("x, %POutfit?0, y", BLOCKS, s) == "x, y"
        assert engine.expand("~zero", BLOCKS, s) == "y"  # nested ?0: lost as well
        assert "smile?0" not in engine.expand("%PHat?0", BLOCKS, s)


def test_zero_records_a_lost_chance_pick_and_not_drawn_line():
    out, pk, us, ce, ev = run("a, %POutfit?0, b", seed=3)
    assert out == "a, b" and us == [] and ev == []
    assert pk == [{"kind": "category", "category": "POutfit", "block": None, "silenced": True, "chance_lost": True}]
    assert chance.chance_lines(ce) == ["🎲 %POutfit?0: not drawn"]
    assert "maid" not in out and "<lora" not in out


def test_zero_expands_in_the_check_path():
    for s in range(50):
        assert expansion.check("x, %PHat?0", BLOCKS, seed=s) == "x, hat"
        assert engine.expand("x, %PHat?0", BLOCKS, s, apply_bans=False) == "x, hat"
        assert engine.expand("~zero", BLOCKS, s, apply_bans=False) == "hat, y"
        out = engine.expand("%POutfit?0", BLOCKS, s, apply_bans=False, lora=False)
        assert out in SHARED


def test_zero_and_hundred_are_not_seed_dependent():
    one = {"hat": BLOCKS["hat"]}
    for prompt in ("%PHat?0", "%PHat?100", "a, %PHat?0, %PHat?100"):
        assert not decided(prompt, one)
        assert not decided(prompt, one, apply_bans=False)
    # ?0 with a bigger pool: lost before the rank is drawn, so no decision either.
    assert not decided("%POutfit?0", BLOCKS)
    assert decided("%POutfit?0", BLOCKS, apply_bans=False)  # expands as %POutfit: rank over 2 blocks
    assert decided("%PHat?30", one)


def test_zero_forced_in_adetailer_text_does_not_roll():
    for s in range(30):
        assert expansion.ad_text("%PHat?0", BLOCKS, s, block="maid", tab=0, forced={"PHat": "hat"},
                                 occupied=None, bans=None) == "hat"
        assert expansion.ad_text("face, %PHat?0", BLOCKS, s, block="maid", tab=0, forced=None,
                                 occupied=None, bans=None) == "face"


def test_pin_removes_a_lost_zero_token_with_its_separator():
    r = picks.expand_one("a, %PHat?0, b", BLOCKS, 5)
    assert r.text == "a, b"
    assert picks.pin_prompt("a, %PHat?0, b", r.picks, BLOCKS) == ("a, b", 1)


# ---------------------------------------------------------------- malformed: never expanded

@pytest.mark.parametrize("tok", MALFORMED)
def test_malformed_stays_byte_identical_at_prompt_level(tok):
    prompt = f"a, {tok}, b"
    for s in SEEDS:
        out, pk, us, ce, ev = run(prompt, seed=s)
        assert out == prompt
        assert pk == [] and us == [] and ce == [] and ev == []
        assert expansion.expand_positive(prompt, BLOCKS, s).text == prompt  # no LoRA either
        assert expansion.check(prompt, BLOCKS, seed=s) == prompt
    assert not decided(prompt)
    assert not decided(prompt, apply_bans=False)


@pytest.mark.parametrize("tok", MALFORMED)
def test_malformed_stays_inside_block_and_sub_texts(tok):
    b = blocks_with(wrap={"category": "PWrap", "text": f"w, {tok}"},
                    holder={"category": "PWrap", "text": "h", "subs": [
                        {"name": "s", "text": f"{tok} x", "mode": "include", "slot": None}]})
    for s in SEEDS:
        assert engine.expand("~wrap", b, s) == f"w, {tok}"
        assert engine.expand("~holder", b, s) == f"h, {tok} x"
        assert engine.expand("~holder.s", b, s) == f"{tok} x"
        assert expansion.check("~wrap", b, seed=s) == f"w, {tok}"


@pytest.mark.parametrize("tok", MALFORMED)
def test_malformed_stays_in_adetailer_text_and_negative(tok):
    for s in SEEDS:
        assert expansion.ad_text(f"face, {tok}", BLOCKS, s, block="maid", tab=0, forced={"POutfit": "maid"},
                                 occupied=None, bans=None) == f"face, {tok}"
        assert expansion.expand_negative(f"bad, {tok}", BLOCKS, s) == (f"bad, {tok}", [])
    b = blocks_with(wrap={"category": "PWrap", "text": "w", "adetailer": [f"eyes, {tok}", "", "", ""]})
    uses = []
    engine.expand("~wrap", b, 1, uses=uses)
    assert adetailer.image_additions(b, uses, 1)[0] == [("wrap", f"eyes, {tok}")]


@pytest.mark.parametrize("tok", MALFORMED)
def test_malformed_stays_in_couple_lines(tok):
    prompt = f"bg, {tok}\nleft, {tok}\nright"
    for s in range(10):
        r = expansion.expand_positive(prompt, BLOCKS, s, couple={"separator": "\n", "background": "first"})
        assert r.text == prompt
        assert r.picks == [] and r.uses == []


def test_malformed_is_not_a_token_of_the_engine():
    # No occ count: the %POutfit after it draws exactly what a lone %POutfit draws.
    for s in SEEDS:
        assert engine.expand("%POutfit?05, %POutfit", BLOCKS, s) == "%POutfit?05, " + engine.expand("%POutfit", BLOCKS, s)
    # No slot: rin keeps its own Outfit sub-block.
    for s in SEEDS:
        assert engine.expand("~rin, %POutfit?150", BLOCKS, s) == "rin, own coat, %POutfit?150"
    # No ban effect / ban event with a banning block next to it.
    out, pk, us, ce, ev = run("~nun, %POutfit?30.5")
    assert out == "nun, %POutfit?30.5" and ev == [] and ce == []
    # Unknown / all-inactive categories with a malformed suffix stay as well.
    assert engine.expand("%Nope?05, %POff?05", BLOCKS, 0) == "%Nope?05, %POff?05"


def test_p5_smile_suffix_is_gone():
    for s in range(100):
        assert engine.expand("%PHat?05", BLOCKS, s) == "%PHat?05"
        assert engine.expand("%PHat?0", BLOCKS, s) == ""


@pytest.mark.parametrize("prompt, out", [
    ("%PHat?", "hat?"), ("%PHat? x", "hat? x"), ("%PHat?.5", "hat?.5"), ("%PHat?100. x", "hat. x"),
])
def test_question_mark_without_digit_is_unchanged(prompt, out):
    assert engine.expand(prompt, BLOCKS, 0) == out


# ---------------------------------------------------------------- preview

def test_preview_warns_about_malformed_not_unknown():
    b = blocks_with(wrap={"category": "PWrap", "text": "w, %PHat?150"})
    body = preview.preview_response("a, %POutfit?05, ~wrap, %POutfit?05, %Nope?3x, %POff?00", 1, load=load(b))
    assert body["unknown"] == [] and body["all_inactive"] == []
    assert body["chance"] == [
        "⚠ %POutfit?05: chance must be a whole number 0–100, left as is",
        "⚠ %PHat?150: chance must be a whole number 0–100, left as is",
        "⚠ %Nope?3x: chance must be a whole number 0–100, left as is",
        "⚠ %POff?00: chance must be a whole number 0–100, left as is",
    ]
    assert body["text"] == "a, %POutfit?05, w, %PHat?150, %POutfit?05, %Nope?3x, %POff?00"


def test_preview_warning_lines_follow_the_dice_lines():
    body = preview.preview_response("%PHat?0, %POutfit?30.5", 1, load=load(BLOCKS))
    assert body["chance"] == ["🎲 %PHat?0: not drawn",
                              "⚠ %POutfit?30.5: chance must be a whole number 0–100, left as is"]


def test_preview_warns_about_malformed_in_adetailer_additions():
    b = blocks_with(wrap={"category": "PWrap", "text": "w", "adetailer": ["eyes, %PHat?05", "", "", ""]})
    body = preview.preview_response("~wrap", 1, load=load(b))
    assert body["chance"] == ["⚠ %PHat?05: chance must be a whole number 0–100, left as is"]
    off = preview.preview_response("~wrap", 1, load=load(b), add_adetailer=False)
    assert off["chance"] == []


def test_preview_warns_in_the_couple_regions_path():
    b = blocks_with(wrap={"category": "PWrap", "text": "w, %PHat?150"})
    payload = {"enable": True, "compatibility": True, "mode": "Basic", "separator": "", "direction": "Horizontal",
               "background": "First Line"}
    body = preview.preview_response("bg, %POutfit?05\n2girls, ~wrap\n2girls, ~rin", 1, load=load(b),
                                    couple_payload=payload, couple_enabled=True)
    assert "regions" in body
    assert body["chance"] == ["⚠ %POutfit?05: chance must be a whole number 0–100, left as is",
                              "⚠ %PHat?150: chance must be a whole number 0–100, left as is"]
    assert body["unknown"] == []


def test_preview_malformed_ignores_lora_texts():
    b = blocks_with(lo={"category": "PWrap", "text": "x", "lora": "<lora:a%PHat?05:1>"})
    assert parser.preview_malformed(engine.expand("~lo", b, 0), b) == []
    assert parser.find_malformed("%A?05 %A?05 %B?1x %A?5") == ["%A?05", "%B?1x"]


# ---------------------------------------------------------------- rename, references, Pin, health

def test_rename_keeps_every_suffix():
    text = "%POutfit?05, %POutfit?30.5, %POutfit?0, %POutfit?30, %POutfit?, %POutfitX?05"
    assert parser.rename_token(text, "%", "POutfit", "Wear") == \
        "%Wear?05, %Wear?30.5, %Wear?0, %Wear?30, %Wear?, %POutfitX?05"
    b = blocks_with(wrap={"category": "PWrap", "text": "w, %POutfit?150",
                          "adetailer": ["%POutfit?05", "", "", ""]})
    new, moved, rewritten = bulk.rename_category(b, "POutfit", "Wear")
    assert new["wrap"]["text"] == "w, %Wear?150" and new["wrap"]["adetailer"][0] == "%Wear?05"
    assert "wrap" in rewritten


def test_malformed_counts_as_a_textual_reference():
    assert parser.references("%POutfit?05", "%", "POutfit")
    assert not parser.references("%POutfit?05", "%", "POutfi")
    b = blocks_with(wrap={"category": "PWrap", "text": "w, %POutfit?150"})
    assert "wrap" in suggest.users_of(b, "%", "POutfit")
    # ... but it is never expanded, so it is no token for replace_tokens / token_names.
    assert parser.token_names("%POutfit?150") == []
    seen = []
    parser.replace_tokens("%POutfit?150, %PHat", lambda *a: seen.append(a))
    assert seen == [("%", "PHat", None, None)]


def test_pin_leaves_malformed_untouched():
    prompt = "a, %POutfit?05, %PHat?0, %PHat, b"
    for s in range(10):
        r = picks.expand_one(prompt, BLOCKS, s)
        assert r.text == "a, %POutfit?05, hat, b"
        assert picks.pin_prompt(prompt, r.picks, BLOCKS) == ("a, %POutfit?05, ~hat, b", 2)


def test_health_does_not_report_malformed_as_unknown_or_self_reference():
    b = {"hat": {"category": "PHat", "text": "%PHat?05, %Nope?150"},
         "off": {"category": "POff", "text": "off", "active": False},
         "user": {"category": "PU", "text": "%POff?00"}}
    kinds = [f["kind"] for f in health.report(b)]
    assert "unknown_ref" not in kinds and "all_inactive_ref" not in kinds and "self_category_ref" not in kinds
