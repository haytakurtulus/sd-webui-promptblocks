"""pb_core.engine: randomness engine v2 for one scope (design notes section 54, step 2a; not wired in).
Seed-independent properties over seed ranges plus a few golden v2 vectors. Pure: no data/ folder is touched
(the engine never reads files; the autouse fixture redirects storage anyway)."""

import copy
import itertools
import random
import time

import pytest

from pb_core import bans as ban_rules
from pb_core import engine, parser, picks, rng, storage

SEEDS = range(200)


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def sub(name, text, mode="include", slot=None, **kw):
    return {"name": name, "text": text, "mode": mode, "slot": slot, **kw}


def base_blocks():
    return {
        "Alice": {"category": "PChar", "text": "alice", "lora": "<lora:alice:0.8>", "subs": [
            sub("armor", "ARMOR", "exclude", "Outfit"),
            sub("dress", "ALICE_DRESS", "include", "Outfit"),
        ]},
        "Bella": {"category": "PChar", "text": "bella", "subs": [sub("outfit", "BELLA_DRESS", "include", "Outfit")]},
        "Snowman": {"category": "Costume", "text": "snowman costume", "slot": "Outfit"},
        "Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit", "lora": "<lora:maid:0.5>"},
        "Ninja": {"category": "Role", "text": "ninja", "bans": ["~happy", "~Snowman"]},
        "happy": {"category": "PEmotion", "text": "smile"},
        "sad": {"category": "PEmotion", "text": "frown"},
        "loop": {"category": "Bad", "text": "~loop"},
    }


# A small but rich block set for the fuzz tests: categories, ?NN, *slot, Random subs (slot-less and slotted),
# nested blocks, bans (incl. a category ban and an ancestor ban), slots.
def fuzz_blocks():
    return {
        "Alice": {"category": "PChar", "text": "alice", "lora": "<lora:alice:1>", "subs": [
            sub("dress", "ALICE_DRESS", "include", "Outfit"), sub("armor", "ARMOR", "random", "Outfit"),
            sub("acc", "~hat", "random", None, chance=40)]},
        "Bella": {"category": "PChar", "text": "bella", "weight": 2, "subs": [
            sub("outfit", "BELLA_DRESS", "include", "Outfit"), sub("blush", "blush, %PEmotion?50", "random")]},
        "Kindred": {"category": "PChar", "text": "kindred, mask", "bans": ["~KissPose", "%PEmotion"]},
        "Ninja": {"category": "PChar", "text": "ninja", "bans": ["~happy", "~Snowman"]},
        "Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit", "lora": "<lora:maid:1>"},
        "Bunny": {"category": "POutfit", "text": "bunny", "slot": "Outfit", "bans": ["~Ninja"]},
        "Swimsuit": {"category": "POutfit", "text": "swimsuit", "slot": "Outfit"},
        "happy": {"category": "PEmotion", "text": "smile"},
        "sad": {"category": "PEmotion", "text": "frown"},
        "angry": {"category": "PEmotion", "text": "angry", "bans": ["~Bunny"]},
        "Hug": {"category": "PPose", "text": "hug, %PChar, %PEmotion"},
        "KissPose": {"category": "PPose", "text": "kiss, %PChar, ~Swimsuit"},
        "Sit": {"category": "PPose", "text": "sitting"},
        "Dance": {"category": "PPose", "text": "dance, %POutfit?50"},
        "Snowman": {"category": "Costume", "text": "snowman", "slot": "Outfit"},
        "hat": {"category": "Acc", "text": "hat", "slot": "Head"},
        "cap": {"category": "Acc", "text": "cap", "slot": "Head", "bans": ["%PPose"]},
    }


FUZZ_TOKENS = ["%PChar", "%POutfit", "%POutfit?30", "%POutfit?100", "%PEmotion", "%PEmotion?50", "%PPose", "~Alice",
               "~Bella", "~Ninja", "~Snowman", "~Alice*Outfit", "~Alice.armor", "~Kindred", "~Hug", "%Acc", "~Bunny",
               "plain tag"]


def fuzz_prompt(seed):
    r = random.Random(seed * 7919)
    return ", ".join(r.choice(FUZZ_TOKENS) for _ in range(r.randint(1, 6)))


def used(prompt, blocks, seed, **kw):
    us = []
    engine.expand(prompt, blocks, seed, uses=us, **kw)
    return [u["block"] for u in us]


def assert_no_ban_violation(names, blocks):
    for a in names:
        for b in names:
            assert not (a != b and ban_rules.covers(ban_rules.block_bans(blocks[a]), b, blocks[b])), (a, b, names)


# --- verified bug repros (section 54 P3a, P3b, P4) -------------------------------------------------------

def test_banned_snowman_does_not_occupy_outfit():
    # P3a: ~Snowman is silenced by Ninja, so it occupies nothing and Alice keeps her dress.
    b = base_blocks()
    for seed in SEEDS:
        ev, occ = [], {}
        out = engine.expand("~Ninja, ~Snowman, ~Alice", b, seed, ban_events=ev, occupied_out=occ)
        assert out == "ninja, alice, ALICE_DRESS, <lora:alice:0.8>"
        assert ev == [{"kind": "silenced", "by": ["Ninja"], "token": "~Snowman"}]
        assert occ == {}


def test_banned_snowman_leaves_the_slot_to_a_chance_pick():
    b = base_blocks()
    for seed in SEEDS:
        ce = []
        out = engine.expand("~Ninja, ~Snowman, %POutfit?100", b, seed, chance_events=ce, lora=False)
        assert out == "ninja, maid"
        assert ce == [{"token": "%POutfit?100", "state": "won", "block": "Maid", "slot": "Outfit", "takes": True}]


def _ghost_blocks():
    return {
        "a": {"category": "CA", "text": "A", "bans": ["~b1"]},
        "b1": {"category": "CB", "text": "B1", "bans": ["~c"]},
        "b2": {"category": "CB", "text": "B2"},
        "c": {"category": "CC", "text": "C"},
    }


def test_ghost_banner_never_silences_c_and_order_does_not_matter():
    # P4: b1 is redrawn away by a, so it must never silence c, whatever the token order.
    b = _ghost_blocks()
    for seed in SEEDS:
        results = set()
        for order in itertools.permutations(["%CC", "%CB", "%CA"]):
            names = used(", ".join(order), b, seed)
            assert "c" in names and "a" in names and "b2" in names and "b1" not in names
            results.add(tuple(sorted(names)))
        assert len(results) == 1


def test_prescan_chain_explicit_calls():
    # The _prescan repro: A bans B, B bans C. A survives, so B is silenced and C stays, in any order.
    b = {"A": {"category": "X", "text": "a", "bans": ["~B"]},
         "B": {"category": "X", "text": "b", "bans": ["~C"]},
         "C": {"category": "X", "text": "c"}}
    for order in itertools.permutations(["~C", "~B", "~A"]):
        assert sorted(used(", ".join(order), b, 0)) == ["A", "C"]


def test_plain_category_pick_behaves_like_the_pinned_block():
    # O1: "%POutfit, ~Alice" == "~Maid, ~Alice" whenever Maid is picked (Tier 1, occupies Outfit).
    b = base_blocks()
    b["Bunny"] = {"category": "POutfit", "text": "bunny", "slot": "Outfit"}
    seen = set()
    for seed in SEEDS:
        pk = []
        out = engine.expand("%POutfit, ~Alice", b, seed, picks=pk)
        picked = pk[0]["block"]
        seen.add(picked)
        assert out == engine.expand(f"~{picked}, ~Alice", b, seed)
        assert "ALICE_DRESS" not in out
    assert seen == {"Maid", "Bunny"}


# --- Pin invariance ---------------------------------------------------------------------------------------

def test_pin_invariance_fuzz():
    b = fuzz_blocks()
    replaced = 0
    for seed in range(300):
        prompt = fuzz_prompt(seed)
        pk, us = [], []
        out = engine.expand(prompt, b, seed, picks=pk, uses=us)
        pinned, n = picks.pin_prompt(prompt, pk, b)
        replaced += n
        assert engine.expand(pinned, b, seed) == out, (seed, prompt, pinned)
        assert_no_ban_violation([u["block"] for u in us], b)
    assert replaced > 300  # the fuzz really pins things


def test_pin_keeps_nested_choices():
    b = fuzz_blocks()
    for seed in SEEDS:
        tr1, tr2, pk = [], [], []
        out = engine.expand("%PPose", b, seed, picks=pk, trace=tr1)
        pinned, _ = picks.pin_prompt("%PPose", pk, b)
        assert engine.expand(pinned, b, seed, trace=tr2) == out
        assert tr1 == tr2


# --- nested blocks (54.6) -----------------------------------------------------------------------------------

def test_nested_explicit_call_occupies_the_slot_in_the_scope():
    b = base_blocks()
    b["Swimsuit"] = {"category": "POutfit", "text": "swimsuit", "slot": "Outfit"}
    b["HugPose"] = {"category": "PPose", "text": "hug, %PChar, ~Swimsuit"}
    for seed in SEEDS:
        occ = {}
        out = engine.expand("%PPose", b, seed, lora=False, occupied_out=occ)
        assert "swimsuit" in out
        assert "DRESS" not in out
        assert occ == {"Outfit": {("Swimsuit", None)}}


def test_nested_banner_bans_a_token_to_its_left():
    b = base_blocks()
    b["NinjaHug"] = {"category": "PPose", "text": "hug, ~Ninja"}
    for seed in SEEDS:
        for prompt in ("%PEmotion, %PPose", "%PPose, %PEmotion"):
            out = engine.expand(prompt, b, seed)
            assert "smile" not in out and "frown" in out and "ninja" in out
        assert "smile" not in engine.expand("~happy, ~NinjaHug", b, seed)


def kiss_blocks():
    return {
        "KissPose": {"category": "PPose", "text": "kiss, %PCharacter"},
        "Sit": {"category": "PPose", "text": "sitting"},
        "Kindred": {"category": "PCharacter", "text": "kindred, mask", "bans": ["~KissPose"]},
        "Alice": {"category": "PCharacter", "text": "alice"},
        "KissKindred": {"category": "Fixed", "text": "kiss, ~Kindred", "bans": []},
    }


def test_ancestor_immunity_category_moves_to_next_rank_entry():
    b = kiss_blocks()
    b["Sit"]["active"] = False
    kindred_first = 0
    for seed in SEEDS:
        ev = []
        out = engine.expand("%PPose", b, seed, ban_events=ev)
        assert out == "kiss, alice"
        ranked = rng.rank_weighted(seed, "pos/main/block/KissPose#0/text/pick/PCharacter#0", [("Alice", 1), ("Kindred", 1)])
        if ranked[0] == "Kindred":
            kindred_first += 1
            assert ev == [{"kind": "kept_out", "by": ["Kindred"], "block": "Kindred", "category": "PCharacter",
                           "ancestor": "KissPose"}]
        else:
            assert ev == []
    assert kindred_first > 50


def test_ancestor_immunity_explicit_call_is_silenced():
    b = kiss_blocks()
    b["KissKindred"]["bans"] = []
    b["KissPose2"] = {"category": "Fixed", "text": "kiss, ~Kindred"}
    b["Kindred"]["bans"] = ["~KissPose2"]
    ev = []
    assert engine.expand("~KissPose2", b, 0, ban_events=ev) == "kiss"
    assert ev == [{"kind": "silenced", "by": ["Kindred"], "token": "~Kindred", "ancestor": "KissPose2"}]


def test_sibling_banner_still_redraws_a_pose():
    b = kiss_blocks()
    for seed in SEEDS:
        assert engine.expand("~Kindred, %PPose", b, seed) == "kindred, mask, sitting"


# --- distributions --------------------------------------------------------------------------------------------

def test_category_weights():
    b = {"a": {"category": "C", "text": "a"}, "b": {"category": "C", "text": "b", "weight": 3}}
    n = 4000
    share = sum(engine.expand("%C", b, s) == "b" for s in range(n)) / n
    assert 0.72 < share < 0.78


def test_chance_rate():
    b = {"a": {"category": "C", "text": "a"}}
    n = 4000
    share = sum(engine.expand("%C?30", b, s) == "a" for s in range(n)) / n
    assert 0.27 < share < 0.33


def test_random_sub_chance():
    b = {"x": {"category": "X", "text": "x", "subs": [sub("r", "R", "random", None, chance=25)]}}
    n = 4000
    share = sum(engine.expand("~x", b, s) == "x, R" for s in range(n)) / n
    assert 0.22 < share < 0.28


def test_rule2_equal_choice():
    b = {"x": {"category": "X", "text": "x", "subs": [sub(f"s{i}", f"S{i}", "include", "Outfit") for i in range(3)]}}
    counts = {}
    for s in range(3000):
        out = engine.expand("~x", b, s)
        assert out.count("S") == 1
        counts[out] = counts.get(out, 0) + 1
    assert len(counts) == 3 and all(900 < c < 1100 for c in counts.values())


def test_slot_draw_equal_choice_includes_exclude_subs():
    b = base_blocks()
    got = {engine.expand("~Alice*Outfit", b, s, lora=False) for s in SEEDS}
    assert got == {"ARMOR", "ALICE_DRESS"}


# --- stability (keyed RNG) -------------------------------------------------------------------------------------

def _big_category(n):
    return {f"b{i}": {"category": "C", "text": f"b{i}"} for i in range(n)}


def test_adding_a_block_changes_few_picks():
    b = _big_category(20)
    b2 = dict(b, extra={"category": "C", "text": "extra"})
    n = 3000
    changed = sum(engine.expand("%C", b, s) != engine.expand("%C", b2, s) for s in range(n))
    assert changed / n < 1 / 21 + 0.02


def test_unrelated_token_before_does_not_change_the_pick():
    b = dict(_big_category(10), z={"category": "Z", "text": "z"}, y={"category": "Y", "text": "y"})
    for s in SEEDS:
        assert engine.expand("%C", b, s) == engine.expand("~z, %Y, %C", b, s).split(", ")[-1]


def test_higher_chance_keeps_every_won_pick():
    b = {"Maid": {"category": "POutfit", "text": "maid"}, "Bunny": {"category": "POutfit", "text": "bunny"}}
    won30 = 0
    for s in range(1000):
        out30 = engine.expand("x, %POutfit?30", b, s)
        out50 = engine.expand("x, %POutfit?50", b, s)
        if out30 != "x":
            won30 += 1
            assert out50 == out30
    assert won30 > 200


def test_domains_and_regions_are_independent():
    b = _big_category(10)
    same = sum(engine.expand("%C", b, s) == engine.expand("%C", b, s, domain="neg") for s in range(1000))
    assert same < 200
    same = sum(engine.expand("%C", b, s) == engine.expand("%C", b, s, region="r0") for s in range(1000))
    assert same < 200


# --- termination / ban fixpoint ---------------------------------------------------------------------------------

def test_mutual_ban_leftmost_wins():
    b = {"A": {"category": "X", "text": "a", "bans": ["~B"]}, "B": {"category": "X", "text": "b", "bans": ["~A"]}}
    assert engine.expand("~A, ~B", b, 0) == "a"
    assert engine.expand("~B, ~A", b, 0) == "b"


def test_three_cycle_terminates_without_violation():
    b = {"A": {"category": "X", "text": "a", "bans": ["~B"]}, "B": {"category": "X", "text": "b", "bans": ["~C"]},
         "C": {"category": "X", "text": "c", "bans": ["~A"]}}
    for order in itertools.permutations(["~A", "~B", "~C"]):
        ev = []
        names = used(", ".join(order), b, 0, ban_events=ev)
        assert len(names) == 1 and names[0] == order[0][1:]
        assert_no_ban_violation(names, b)
        assert any(e.get("cycle") for e in ev)


def test_ban_slot_paradox_terminates():
    # Maid takes the Outfit slot, Ninja bans Maid, Bunny bans Ninja; every order, many seeds.
    b = {"Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit"},
         "Bunny": {"category": "POutfit", "text": "bunny", "slot": "Outfit", "bans": ["~Ninja"]},
         "Ninja": {"category": "Role", "text": "ninja", "bans": ["~Maid"]},
         "Alice": {"category": "PChar", "text": "alice", "subs": [sub("dress", "DRESS", "include", "Outfit")]}}
    toks = ["%POutfit?100", "~Ninja", "%POutfit?60", "~Alice"]
    for seed in range(60):
        for order in itertools.permutations(toks):
            names = used(", ".join(order), b, seed)
            assert_no_ban_violation(names, b)
            assert sum(n in ("Maid", "Bunny") for n in names) <= 1  # Tier 2: one holder
            out = engine.expand(", ".join(order), b, seed)
            assert not ("DRESS" in out and ("maid" in out or "bunny" in out))


def _random_graph(r):
    names = [f"b{i}" for i in range(8)]
    cats = ["CA", "CB", "CC"]
    blocks = {}
    for i, n in enumerate(names):
        b = {"category": cats[i % 3], "text": n}
        if r.random() < 0.3:
            b["slot"] = "S"
        if r.random() < 0.25:
            b["text"] = n + ", " + r.choice(["%CA", "%CB?50", "~b" + str(r.randrange(8))])
        bl = ["~" + r.choice(names) for _ in range(r.randint(0, 2))]
        if r.random() < 0.1:
            bl.append("%" + r.choice(cats))
        if bl:
            b["bans"] = bl
        blocks[n] = b
    return blocks


def test_random_ban_graphs_terminate_without_violation_and_are_deterministic():
    toks = ["%CA", "%CB", "%CC", "%CA?60", "%CB?100"] + [f"~b{i}" for i in range(8)]
    for seed in range(400):
        r = random.Random(seed)
        b = _random_graph(r)
        prompt = ", ".join(r.choice(toks) for _ in range(r.randint(1, 6)))
        try:
            us = []
            out = engine.expand(prompt, b, seed, uses=us)
        except parser.BlockCycleError:
            continue
        assert_no_ban_violation([u["block"] for u in us], b)
        assert engine.expand(prompt, b, seed) == out


# --- unchanged behaviours ------------------------------------------------------------------------------------------

def test_unknown_tokens_untouched():
    b = base_blocks()
    assert engine.expand("~nope, %Nope, ~Alice.nosub, ~Alice*Nope, ~nope.x, x", b, 0) == \
        "~nope, %Nope, ~Alice.nosub, ~Alice*Nope, ~nope.x, x"
    assert engine.expand("~sad.", b, 0) == "frown."
    assert engine.expand("~sad*", b, 0) == "frown*"
    # Section 54.3 / O8 (P5 gone): ?0 is always lost, a malformed suffix leaves the whole token as is.
    assert engine.expand("%PEmotion?0, %PEmotion?05x", b, 0) == "%PEmotion?05x"


def test_lora_once_and_lora_off():
    b = base_blocks()
    out = engine.expand("~Alice.dress, ~Alice", b, 0)
    assert out.count("<lora:alice:0.8>") == 1
    assert out == "ALICE_DRESS, <lora:alice:0.8>, alice"
    assert engine.expand("~Alice", b, 0, lora=False) == "alice, ALICE_DRESS"
    assert engine.expand("~Alice.armor", b, 0) == "ARMOR, <lora:alice:0.8>"  # Exclude sub called directly


def test_own_slot_exception():
    b = base_blocks()
    b["Swim"] = {"category": "POutfit", "text": "swim", "slot": "Outfit", "subs": [sub("bikini", "BIKINI", "include", "Outfit")]}
    assert engine.expand("~Swim", b, 0) == "swim, BIKINI"
    assert engine.expand("~Swim.bikini, ~Swim", b, 0) == "BIKINI, swim"
    assert engine.expand("~Alice.armor, ~Swim", b, 0, lora=False) == "ARMOR, swim"
    assert engine.expand("~Alice*Outfit, ~Alice", b, 0, lora=False).endswith(", alice")


def test_apply_bans_false():
    b = base_blocks()
    assert engine.expand("~Ninja, ~happy, ~Snowman, ~Alice", b, 0, apply_bans=False, lora=False) == \
        "ninja, smile, snowman costume, alice"
    for seed in range(50):
        ce = []
        assert engine.expand("%POutfit?1", b, seed, apply_bans=False, chance_events=ce, lora=False) == "maid"
        assert ce == []
    assert engine.expand("~sad", b, 0, apply_bans=False, bans={"x": ["~sad"]}) == "frown"


def test_forced_and_image_bans():
    b = base_blocks()
    for seed in range(50):
        assert engine.expand("%PEmotion, %PEmotion?1", b, seed, forced={"PEmotion": "happy"}) == "smile, smile"
        ev = []
        assert engine.expand("%PEmotion, x", b, seed, forced={"PEmotion": "happy"}, bans={"Ninja": ["~happy"]},
                             ban_events=ev) == "x"
        assert ev == [{"kind": "silenced", "by": ["Ninja"], "token": "~happy", "via": "%PEmotion"}]
        assert engine.expand("%PEmotion", b, seed, bans={"Ninja": ["~happy"]}) == "frown"


def test_max_depth_and_inactive():
    b = base_blocks()
    with pytest.raises(parser.BlockCycleError):
        engine.expand("~loop", b, 0)
    with pytest.raises(parser.BlockCycleError):
        engine.expand("~loop", b, 0, apply_bans=False)
    chain = {f"l{i}": {"category": "L", "text": f"~l{i + 1}"} for i in range(5)}
    chain["l5"] = {"category": "L", "text": "end"}
    assert engine.expand("~l1", chain, 0) == "end"  # 5 levels of texts are fine
    with pytest.raises(parser.BlockCycleError):
        engine.expand("~l0", chain, 0)
    b["happy"]["active"] = False
    assert {engine.expand("%PEmotion", b, s) for s in SEEDS} == {"frown"}
    assert engine.expand("~happy", b, 0) == "smile"  # explicit calls ignore the active flag
    b["sad"]["active"] = False
    assert engine.expand("%PEmotion, x", b, 0) == "%PEmotion, x"  # all inactive: untouched


def test_silenced_token_cleaning():
    b = base_blocks()
    assert engine.expand("a, ~Ninja, ~happy, b", b, 0) == "a, ninja, b"
    assert engine.expand("(~happy:1.2), ~Ninja", b, 0) == "ninja"
    assert engine.expand("a,\n%POutfit?1\nb", b, 1) in ("a,\nmaid, <lora:maid:0.5>\nb", "a,\nb")


# --- record shapes ---------------------------------------------------------------------------------------------------

def test_record_shapes():
    b = fuzz_blocks()
    seed = next(s for s in range(500)
                if (lambda pk: pk[0]["block"] == "Bella")(_picks("%PChar, ~Alice*Outfit", b, s)))
    pk, us, tr = [], [], []
    engine.expand("%PChar, ~Alice*Outfit", b, seed, picks=pk, uses=us, trace=tr)
    assert pk[0] == {"kind": "category", "category": "PChar", "block": "Bella"}
    assert pk[1]["kind"] == "slot" and pk[1]["name"] == "Alice" and pk[1]["slot"] == "Outfit"
    assert us[0] == {"block": "Bella", "via": "category", "depth": 0, "category": "PChar"}
    assert {"block": "Alice", "via": "slot", "depth": 0, "slot": "Outfit", "sub": pk[1]["sub"]} in us
    assert ("Alice", pk[1]["sub"]) in tr
    assert ("Bella", "outfit") not in tr  # Outfit occupied by the explicit slot draw
    assert picks.summary(pk, tr).startswith("PChar=Bella, Alice*Outfit=")


def _picks(prompt, b, s):
    pk = []
    engine.expand(prompt, b, s, picks=pk)
    return pk


def test_chance_events_and_picks_for_lost_and_dropped():
    b = base_blocks()
    lost = next(s for s in range(200) if engine.expand("%POutfit?30", b, s) == "")
    pk, ce = [], []
    engine.expand("%POutfit?30", b, lost, picks=pk, chance_events=ce)
    assert pk == [{"kind": "category", "category": "POutfit", "block": None, "silenced": True, "chance_lost": True}]
    assert ce == [{"token": "%POutfit?30", "state": "lost", "block": None, "slot": None, "takes": False}]
    pk, ce = [], []
    assert engine.expand("~Snowman, %POutfit?100", b, 0, picks=pk, chance_events=ce) == "snowman costume"
    assert ce == [{"token": "%POutfit?100", "state": "dropped", "block": None, "slot": "Outfit", "takes": False}]
    assert pk[0]["chance_lost"] is True
    assert picks.pin_prompt("~Snowman, %POutfit?100", pk, b)[0] == "~Snowman"
    ce = []
    engine.expand("%POutfit?100", b, 0, chance_events=ce, nested_chance=True)
    assert ce == []


def test_uses_order_and_depth():
    b = fuzz_blocks()
    us = []
    engine.expand("~Hug, ~Snowman", b, 3, uses=us)
    assert us[0] == {"block": "Hug", "via": "block", "depth": 0}
    assert us[1]["via"] == "category" and us[1]["depth"] == 1 and us[1]["category"] == "PChar"
    assert us[-1] == {"block": "Snowman", "via": "block", "depth": 0}


def test_occupied_argument_and_out():
    b = base_blocks()
    assert engine.expand("~Alice", b, 0, occupied={"Outfit"}, lora=False) == "alice"
    assert engine.expand("~Alice", b, 0, occupied={"Outfit": {("Alice", None)}}, lora=False) == "alice, ALICE_DRESS"
    assert engine.expand("%POutfit?100", b, 0, occupied={"Outfit"}) == ""
    occ = {"stale": set()}
    engine.expand("~Alice.armor, ~Maid, ~Alice*Outfit, ~Ninja, ~Snowman", b, 0, occupied_out=occ)
    assert occ == {"Outfit": {("Alice", "armor"), ("Maid", None), ("Alice", "*Outfit")}}


# --- key grammar (part of the rng: 2 contract) ------------------------------------------------------------------------

def test_key_grammar():
    b = {"a": {"category": "C", "text": "a"}, "bb": {"category": "C", "text": "bb", "weight": 2},
         "P": {"category": "Q", "text": "p, %C", "subs": [sub("r", "R", "random", None),
                                                           sub("s1", "S1", "include", "Sl"), sub("s2", "S2", "include", "Sl")]}}
    items = [("a", 1), ("bb", 2)]
    for seed in range(50):
        assert engine.expand("%C", b, seed) == rng.rank_weighted(seed, "pos/main/pick/C#0", items)[0]
        assert engine.expand("x, %C, %C", b, seed).split(", ")[2] == \
            rng.rank_weighted(seed, "pos/main/pick/C#1", items)[0]
        won = rng.roll(seed, "pos/main/chance/C#1", 40)
        assert (engine.expand("%C, %C?40", b, seed).count(", ") == 1) == won
        out = engine.expand("%Q", b, seed).split(", ")
        E = "pos/main/block/P#0"
        assert out[1] == rng.rank_weighted(seed, E + "/text/pick/C#0", items)[0]
        assert ("R" in out) == rng.roll(seed, E + "/sub_roll/r", 50)
        assert out[-1] == {"s1": "S1", "s2": "S2"}[rng.pick_weighted(seed, E + "/sub_slot/Sl", [("s1", 1), ("s2", 1)])]
        assert engine.expand("~P.r", b, seed) == "R"
    d = {"x": {"category": "X", "text": "x", "subs": [sub("o1", "O1 %C", "exclude", "Out"), sub("o2", "O2 %C", "exclude", "Out")]},
         "a": b["a"], "bb": b["bb"]}
    for seed in range(50):
        drawn = rng.pick_weighted(seed, "pos/main/slotdraw/x*Out#0", [("o1", 1), ("o2", 1)])
        got = engine.expand("~x*Out", d, seed)
        pick = rng.rank_weighted(seed, f"pos/main/sub/x.{drawn}#0/text/pick/C#0", items)[0]
        assert got == f"{drawn.upper()} {pick}"


# --- golden v2 vectors ------------------------------------------------------------------------------------------------

GOLDEN = [
    ("%PChar, %PEmotion", 0, {}, "bella, BELLA_DRESS, blush, frown"),
    ("%PPose, %POutfit?30", 1, {}, "sitting"),
    ("~Alice*Outfit, ~Bella", 2, {}, "ARMOR, <lora:alice:1>, bella"),
    ("%PChar, %PChar, %Acc", 3, {}, "ninja, ninja, hat"),
    ("~Hug, ~Ninja", 4, {}, "hug, alice, ARMOR, hat, <lora:alice:1>, angry, ninja"),
    ("%POutfit?100, ~Alice, %PEmotion?50", 5, {}, "swimsuit, alice, <lora:alice:1>, angry"),
    ("%PEmotion, %PChar", 6, {"domain": "neg"}, "angry, ninja"),
]


@pytest.mark.parametrize("prompt,seed,kw,want", GOLDEN)
def test_golden_vectors(prompt, seed, kw, want):
    assert engine.expand(prompt, fuzz_blocks(), seed, **kw) == want


# --- misc ---------------------------------------------------------------------------------------------------------------

def test_input_not_modified_and_seed_type():
    b = fuzz_blocks()
    before = copy.deepcopy(b)
    for seed in range(30):
        engine.expand(fuzz_prompt(seed), b, seed)
    assert b == before
    with pytest.raises(TypeError):
        engine.expand("%PChar", b, "1")


def test_performance_smoke():
    b = {}
    for c in ["CA", "CB", "CC", "CD", "CE"]:
        for i in range(200):
            b[f"{c}{i}"] = {"category": c, "text": f"{c.lower()} {i}", "weight": 1 + i % 3}
    b["CA3"]["bans"] = ["~CB7", "%CE"]
    prompt = "%CA, %CB, %CC, %CD, %CE, %CA?50, %CB, ~CC3, ~CD4, %CC?30"
    times = []
    for seed in range(30):
        t = time.perf_counter()
        engine.expand(prompt, b, seed)
        times.append(time.perf_counter() - t)
    times.sort()
    assert times[len(times) // 2] < 0.020


def test_slotted_sub_text_is_solved_late():
    # Slotted automatic subs are chosen from the final occupied map; their tokens see every earlier ban but
    # never silence or occupy anything of the main solve (documented limit, see the module docstring).
    b = base_blocks()
    b["Cara"] = {"category": "PChar2", "text": "cara", "subs": [
        sub("look", "~happy, ~Ninja", "include", "Face"), sub("hat", "~Snowman", "include", "Head")]}
    out = engine.expand("~Ninja, ~Cara, ~Alice", b, 0, lora=False)
    assert out == "ninja, cara, ninja, alice, ALICE_DRESS"  # ~happy and ~Snowman silenced; Outfit stays free
    occ = {}
    assert engine.expand("~happy, ~Cara", b, 0, lora=False, occupied_out=occ) == \
        "smile, cara, ninja"  # the late ~Ninja silences the late ~happy / ~Snowman, never the main ~happy
    assert occ == {}


def test_forced_applies_at_every_depth():
    b = fuzz_blocks()
    for seed in range(40):
        out = engine.expand("~Hug", b, seed, forced={"PChar": "Bella", "PEmotion": "sad"}, lora=False)
        assert out.startswith("hug, bella, BELLA_DRESS") and out.endswith("frown")
