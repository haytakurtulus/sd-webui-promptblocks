"""Region expansion (design notes section 52, step A): pb_core/regions.py and picks.expand_recorded(regions=)."""
import random

import pytest

from pb_core import expansion, parser, picks, regions, storage

SEEDS = range(60)


def sub(name, text, mode="include", slot=None):
    return {"name": name, "text": text, "mode": mode, "slot": slot}


def make_blocks():
    return {
        "Alice": {"category": "PChar", "text": "alice", "lora": "<lora:alice:0.8>", "subs": [
            sub("armor", "ARMOR", "exclude", "Outfit"),
            sub("dress", "ALICE_DRESS", "include", "Outfit"),
        ]},
        "Bella": {"category": "PChar", "text": "bella", "lora": "<lora:bella:1>", "subs": [
            sub("outfit", "BELLA_DRESS", "include", "Outfit"),
        ]},
        "Snowman": {"category": "Costume", "text": "snowman costume", "slot": "Outfit"},
        "Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit", "lora": "<lora:maid:0.5>"},
        "Ninja": {"category": "Role", "text": "ninja", "bans": ["~happy"]},
        "happy": {"category": "PEmotion", "text": "smile"},
        "sad": {"category": "PEmotion", "text": "frown"},
        "loop": {"category": "Bad", "text": "~loop"},
    }


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def run(prompt, seed=0, blocks=None, **kw):
    return regions.expand_regions(prompt, blocks or make_blocks(), random.Random(seed), **kw)


# --- slots ---------------------------------------------------------------------------------------------

def test_explicit_sub_in_one_region_does_not_remove_outfit_in_another():
    blocks = make_blocks()
    assert run("~Alice.armor\n~Bella", lora=False) == "ARMOR\nbella, BELLA_DRESS"
    # Contrast: one prompt (today) -> the explicit call occupies the slot for the whole prompt.
    assert parser.expand("~Alice.armor, ~Bella", blocks, random.Random(0), lora=False) == "ARMOR, bella"


def test_region_own_occupancy_still_applies_inside_the_region():
    assert run("~Snowman, ~Alice\n~Bella", lora=False) == "snowman costume, alice\nbella, BELLA_DRESS"
    assert run("~Alice.armor, ~Alice\n~Alice", lora=False) == "ARMOR, alice\nalice, ALICE_DRESS"


@pytest.mark.parametrize("background,prompt,expected", [
    ("first", "~Snowman\n~Alice\n~Bella", "snowman costume\nalice\nbella"),
    ("last", "~Alice\n~Bella\n~Snowman", "alice\nbella\nsnowman costume"),
])
def test_common_region_slot_reaches_every_region(background, prompt, expected):
    assert run(prompt, background=background, lora=False) == expected


def test_common_region_sees_only_its_own_occupancy():
    out = run("~Alice\n~Alice.armor\n~Snowman, ~Bella", background="first", lora=False)
    assert out == "alice, ALICE_DRESS\nARMOR\nsnowman costume, bella"


def test_without_background_no_line_is_common():
    assert run("~Snowman\n~Alice\n~Bella", lora=False) == "snowman costume\nalice, ALICE_DRESS\nbella, BELLA_DRESS"


def test_own_slot_exception_with_common_occupier():
    # ~Snowman in the common region and in a region: the Snowman block itself is never blocked by its own
    # slot (it has no slotted subs anyway), and the region's other blocks lose their outfit.
    out = run("~Snowman\n~Snowman, ~Bella", background="first", lora=False)
    assert out == "snowman costume\nsnowman costume, bella"


def test_chance_slot_takeover_is_per_region():
    for seed in SEEDS:
        ce = []
        out = run("%POutfit?100, ~Alice\n~Bella", seed, lora=False, chance_events=ce)
        assert out == "maid, alice\nbella, BELLA_DRESS"
        assert [(e["state"], e["slot"], e["takes"], e["region"]) for e in ce] == [("won", "Outfit", True, 0)]
    # Contrast: one prompt -> the won pick takes the slot for the whole prompt.
    blocks = make_blocks()
    assert parser.expand("%POutfit?100, ~Alice, ~Bella", blocks, random.Random(0), lora=False) == "maid, alice, bella"


def test_chance_takeover_in_common_region_reaches_every_region():
    ce = []
    out = run("%POutfit?100\n~Alice\n~Bella", background="first", lora=False, chance_events=ce)
    assert out == "maid\nalice\nbella"
    assert [(e["state"], e["region"]) for e in ce] == [("won", None)]


def test_region_chance_pick_dropped_when_common_occupies_slot_and_line_kept():
    ce = []
    out = run("~Snowman\n%POutfit?100", background="first", lora=False, chance_events=ce)
    assert out == "snowman costume\n"
    assert [(e["state"], e["slot"], e["region"]) for e in ce] == [("dropped", "Outfit", 0)]


def test_region_chance_does_not_reach_other_region_chance():
    ce = []
    out = run("%POutfit?100\n%POutfit?100", lora=False, chance_events=ce)
    assert out == "maid\nmaid"
    assert [(e["state"], e["region"]) for e in ce] == [("won", 0), ("won", 1)]


# --- bans ----------------------------------------------------------------------------------------------

def emotions(seed_range, prompt, line, **kw):
    return {run(prompt, s, lora=False, **kw).split("\n")[line] for s in seed_range}


def test_region_ban_stays_inside_its_region():
    assert emotions(SEEDS, "~Ninja, %PEmotion\n%PEmotion", 0) == {"ninja, frown"}
    assert emotions(SEEDS, "~Ninja, %PEmotion\n%PEmotion", 1) == {"smile", "frown"}
    assert run("~Ninja, ~happy\n~happy", lora=False) == "ninja\nsmile"


def test_common_region_bans_apply_in_every_region():
    assert emotions(SEEDS, "~Ninja\n%PEmotion\n%PEmotion", 1, background="first") == {"frown"}
    assert emotions(SEEDS, "%PEmotion\n%PEmotion\n~Ninja", 0, background="last") == {"frown"}
    ev = []
    out = run("~Ninja\n~happy\n~sad", background="first", lora=False, ban_events=ev)
    assert out == "ninja\n\nfrown"
    assert [(e["kind"], e["by"], e.get("token"), e["region"]) for e in ev] == [("silenced", ["Ninja"], "~happy", 0)]


def test_common_region_not_affected_by_region_bans():
    assert run("~happy\n~Ninja, %PEmotion", background="first", lora=False).split("\n")[0] == "smile"
    assert emotions(SEEDS, "%PEmotion\n~Ninja", 0, background="first") == {"smile", "frown"}


# --- LoRA ----------------------------------------------------------------------------------------------

def test_lora_once_at_end_of_last_line():
    out = run("~Alice\n~Bella\n~Alice")
    assert out == ("alice, ALICE_DRESS\nbella, BELLA_DRESS\n"
                   "alice, ALICE_DRESS, <lora:alice:0.8>, <lora:bella:1>")
    assert out.count("<lora:alice") == 1 and out.count("\n") == 2


def test_lora_order_follows_expansion_order_common_first():
    out = run("~Alice\n~Bella", background="last")
    assert out == "alice, ALICE_DRESS\nbella, BELLA_DRESS, <lora:bella:1>, <lora:alice:0.8>"


def test_lora_off():
    out = run("~Alice\n~Bella\n%POutfit?100", lora=False)
    assert "<lora" not in out


def test_lora_on_empty_or_comma_ended_last_line():
    assert run("~Alice\n") == "alice, ALICE_DRESS\n<lora:alice:0.8>"
    assert run("~Bella\nx, ") == "bella, BELLA_DRESS\nx, <lora:bella:1>"
    assert run("~Bella\nx") == "bella, BELLA_DRESS\nx, <lora:bella:1>"
    assert run("a\nb") == "a\nb"  # no LoRA used: last line untouched


def test_lora_of_slot_and_sub_calls_and_nested_blocks():
    blocks = make_blocks()
    blocks["scene"] = {"category": "S", "text": "~Maid, park"}
    out = run("~Alice.armor\n~scene", blocks=blocks)
    assert out == "ARMOR\nmaid, park, <lora:alice:0.8>, <lora:maid:0.5>"


def test_silenced_block_adds_no_lora():
    blocks = make_blocks()
    blocks["happy"]["lora"] = "<lora:happy:1>"
    assert "<lora:happy" not in run("~Ninja\n~happy", background="first", blocks=blocks)
    assert "<lora:happy" in run("~Ninja\n~happy", blocks=blocks)


# --- separators / empty lines --------------------------------------------------------------------------

def test_separators_and_empty_lines_preserved():
    assert run("a\n\n~Snowman\n", lora=False) == "a\n\nsnowman costume\n"
    assert run("\n", lora=False) == "\n"
    assert run("~Bella AND ~Snowman AND ", separator=" AND ") == \
        "bella, BELLA_DRESS AND snowman costume AND <lora:bella:1>"


def test_newline_only_splits_on_exact_separator():
    # With a custom separator, newlines are ordinary text inside a region.
    out = run("~Alice.armor\n~Bella|~Bella", separator="|", lora=False)
    assert out == "ARMOR\nbella|bella, BELLA_DRESS"


def test_invalid_arguments():
    with pytest.raises(ValueError):
        run("a\nb", separator="")
    with pytest.raises(ValueError):
        run("a\nb", background="middle")


# --- order, determinism, records -----------------------------------------------------------------------

def test_deterministic_for_a_seed():
    prompt = "%PChar, %PEmotion\n%PChar?50\n~Ninja, %PEmotion"
    for seed in SEEDS:
        assert run(prompt, seed, background="last") == run(prompt, seed, background="last")


def test_common_region_expanded_first_with_one_shared_rng():
    blocks = make_blocks()
    prompt = "%PEmotion\n%PChar\n%PEmotion, %PChar"
    for seed in SEEDS:
        rng = random.Random(seed)
        lines = prompt.split("\n")
        common = parser.expand(lines[2], blocks, rng, lora=False)
        first = parser.expand(lines[0], blocks, rng, lora=False)
        second = parser.expand(lines[1], blocks, rng, lora=False)
        r = random.Random(seed)
        assert regions.expand_regions(prompt, blocks, r, background="last", lora=False) == \
            "\n".join([first, second, common])
        assert r.random() == rng.random()


def test_records_in_text_order_with_region_index():
    trace, pk, us = [], [], []
    run("%PEmotion\n%PChar\n~Snowman", 3, background="last", trace=trace, picks=pk, uses=us)
    assert [(p["kind"], p["category"], p["region"]) for p in pk] == \
        [("category", "PEmotion", 0), ("category", "PChar", 1)]
    assert [u["region"] for u in us] == [0, 1, None]
    assert us[-1]["block"] == "Snowman"
    assert trace == []  # the common Snowman blocks the outfit of the drawn character


def test_picks_in_text_order_with_background_last():
    for seed in SEEDS:
        pk = []
        out = run("%PChar\n%PEmotion", seed, background="last", lora=False, picks=pk)
        lines = out.split("\n")
        assert [(p["category"], p["region"]) for p in pk] == [("PChar", 0), ("PEmotion", None)]
        assert lines[1] == {"happy": "smile", "sad": "frown"}[pk[1]["block"]]


def test_pin_prompt_pins_each_token_to_its_own_line_with_background_last():
    blocks = make_blocks()
    prompt = "%PEmotion, ~Bella\n%PEmotion"
    seen = set()
    for seed in SEEDS:
        pk = []
        out = regions.expand_regions(prompt, blocks, random.Random(seed), background="last", lora=False, picks=pk)
        pinned, n = picks.pin_prompt(prompt, pk, blocks)
        assert n == 2
        lines = out.split("\n")
        expected = [{"smile": "~happy", "frown": "~sad"}[lines[0].split(", ")[0]],
                    {"smile": "~happy", "frown": "~sad"}[lines[1]]]
        assert pinned == expected[0] + ", ~Bella\n" + expected[1]
        assert regions.expand_regions(pinned, blocks, random.Random(0), background="last", lora=False) == out
        seen.add(tuple(expected))
    assert ("~happy", "~sad") in seen or ("~sad", "~happy") in seen  # lines differ for some seed


def test_region_index_skips_common_first_line():
    pk = []
    run("%PEmotion\n%PChar\n%PEmotion", 1, background="first", picks=pk)
    assert [(p["category"], p["region"]) for p in pk] == [("PEmotion", None), ("PChar", 0), ("PEmotion", 1)]


def test_trace_collects_tuples_over_regions():
    trace = []
    run("~Alice\n~Bella", trace=trace)
    assert trace == [("Alice", "dress"), ("Bella", "outfit")]


def test_duplicate_picks_across_regions_allowed():
    outs = {run("%PChar\n%PChar", s, lora=False) for s in SEEDS}
    assert any(o.split("\n")[0] == o.split("\n")[1] for o in outs)


def test_block_cycle_error_propagates():
    with pytest.raises(parser.BlockCycleError):
        run("a\n~loop")
    with pytest.raises(parser.BlockCycleError):
        run("~loop\nb", background="first")


# --- no-region equivalence ------------------------------------------------------------------------------

@pytest.mark.parametrize("prompt", [
    "~Alice.armor, ~Bella, %PEmotion",
    "%PChar, %POutfit?40, ~Ninja, %PEmotion",
    "plain text",
    "",
])
@pytest.mark.parametrize("background", [None, "first", "last"])
def test_no_separator_equals_parser_expand(prompt, background):
    blocks = make_blocks()
    for seed in range(25):
        for lora in (True, False):
            ra, rb = random.Random(seed), random.Random(seed)
            rec_a = {k: [] for k in ("trace", "picks", "uses", "ban_events", "chance_events")}
            rec_b = {k: [] for k in rec_a}
            a = regions.expand_regions(prompt, blocks, ra, background=background, lora=lora, **rec_a)
            b = parser.expand(prompt, blocks, rb, lora=lora, **rec_b)
            assert a == b
            assert rec_a == rec_b
            assert ra.random() == rb.random()


# --- picks.expand_recorded ------------------------------------------------------------------------------

def test_expand_recorded_without_regions_unchanged():
    blocks = make_blocks()
    prompts = ["%PChar\n~Alice.armor, ~Bella", "~Ninja, %PEmotion"]
    us, ev = [], []
    got = picks.expand_recorded(prompts, [5, 6], blocks, uses=us, ban_events=ev)
    # Section 54 step 3b: without regions every prompt is engine v2 (expansion.expand_positive).
    want = [expansion.expand_positive(p, blocks, s) for p, s in zip(prompts, [5, 6])]
    assert got == ([w.text for w in want], [w.picks for w in want], [w.trace for w in want])
    assert us == [w.uses for w in want] and ev == [w.ban_events for w in want]
    assert all("region" not in u for x in us for u in x)


def test_expand_recorded_with_regions():
    # Section 54 step 3c: with a regions dict every prompt is engine v2 lines (expansion.expand_positive with
    # couple=...); the records and structure per image are the ones expand_positive returns.
    blocks = make_blocks()
    prompts = ["~Snowman\n~Alice\n%PChar", "~Alice.armor\n~Bella\nbest"]
    us, ev, occ, sts = [], [], [], []
    settings = {"separator": "\n", "background": "first"}
    texts, pk, tr = picks.expand_recorded(prompts, [1, 2], blocks, uses=us, ban_events=ev, occupied=occ,
                                          structures=sts, regions=settings)
    for i, (p, s) in enumerate(zip(prompts, [1, 2])):
        want = expansion.expand_positive(p, blocks, s, couple=settings)
        assert texts[i] == want.text and pk[i] == want.picks and tr[i] == want.trace and us[i] == want.uses
        assert ev[i] == want.ban_events and occ[i] == want.occupied and sts[i] == want.structure
        assert sts[i]["kind"] == "regions"
    # Background line "~Alice.armor" occupies Outfit for every region: Bella gets no outfit.
    assert texts[1] == "ARMOR\nbella\nbest, <lora:alice:0.8>, <lora:bella:1>"
    # Missing keys: new line separator, no background line (2 lines are enough then).
    defaults = picks.expand_recorded(["~Alice.armor\n~Bella"], [0], blocks, regions={})
    assert defaults[0] == ["ARMOR\nbella, BELLA_DRESS, <lora:alice:0.8>, <lora:bella:1>"]
