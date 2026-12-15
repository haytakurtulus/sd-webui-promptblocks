"""Chance category call %Category?NN (design notes section 43)."""
import copy
import random

import pytest

from pb_core import adetailer, bans, bulk, chance, create, engine, generate, health, parser, picks, rng, state, suggest

BLOCKS = {
    "saber": {"category": "PChar", "text": "saber", "subs": [
        {"name": "armor", "text": "own armor", "mode": "include", "slot": "Outfit"}]},
    "rin": {"category": "PChar", "text": "rin", "subs": [
        {"name": "coat", "text": "own coat", "mode": "include", "slot": "Outfit"},
        {"name": "bow", "text": "bow", "mode": "include", "slot": None}]},
    "nun": {"category": "PChar", "text": "nun", "bans": ["%POutfit"], "subs": [
        {"name": "habit", "text": "own habit", "mode": "include", "slot": "Outfit"}]},
    "maid": {"category": "POutfit", "text": "maid dress", "slot": "Outfit", "lora": "<lora:maid:1>",
             "adetailer": ["maid face", "", "", ""]},
    "suit": {"category": "POutfit", "text": "suit", "slot": "Outfit", "lora": "<lora:suit:1>",
             "adetailer": ["suit face", "", "", ""]},
    "hat": {"category": "PHat", "text": "hat"},
    "off": {"category": "POff", "text": "off", "active": False},
}
SHARED = ("maid dress", "suit")
OWN = ("own armor", "own coat", "own habit")


def blocks_with(**extra):
    return {**copy.deepcopy(BLOCKS), **extra}


def no_nun():
    b = blocks_with()
    del b["nun"]
    return b


def run(prompt, blocks=BLOCKS, seed=0, **kw):
    pk, us, ce, ev, tr = [], [], [], [], []
    out = engine.expand(prompt, blocks, seed, picks=pk, uses=us, chance_events=ce, ban_events=ev, trace=tr, **kw)
    return out, pk, us, ce, ev


def decided(prompt, blocks=BLOCKS, seed=0, **kw):
    # Engine v2's "decided" signal: did the expansion make any seed-dependent decision (section 54)?
    out = {}
    engine.expand(prompt, blocks, seed, decisions_out=out, **kw)
    return out["decided"]


def count(out, words):
    return sum(w in out for w in words)


# ---------------------------------------------------------------- syntax

@pytest.mark.parametrize("text, part", [
    ("%A?1", "1"), ("%A?30", "30"), ("%A?100", "100"), ("%A?30, x", "30"), ("%A?30.", "30"), ("%A?30. x", "30"),
    ("(%A?30:1.2)", "30"), ("%A?30%B", "30"), ("%A?30~b", "30"), ("%A?30-x", "30"), ("%A?0", "0"), ("%A?0, x", "0"),
    ("%A?", None), ("%A? 30", None), ("%A?-3", None), ("%A??30", None), ("%A?.5", None),
])
def test_grammar(text, part):
    m = parser._TOKEN.search(text)
    assert m.group(7) == part and m.group(8) is None
    assert m.group(0) == ("%A" if part is None else "%A?" + part)
    assert parser.has_chance_token(text) == (part is not None)
    assert parser.token_names(text)[0] == ("%", "A")


# Section 54.3 / O8: "?" + a digit that is not a canonical 0..100 is a malformed chance token (the whole run).
@pytest.mark.parametrize("text, token", [
    ("%A?00", "%A?00"), ("%A?05", "%A?05"), ("%A?030", "%A?030"), ("%A?101", "%A?101"), ("%A?150", "%A?150"),
    ("%A?500", "%A?500"), ("%A?1000", "%A?1000"), ("%A?30x", "%A?30x"), ("%A?30_", "%A?30_"), ("%A?3_", "%A?3_"),
    ("%A?30.5", "%A?30.5"), ("%A?100.5", "%A?100.5"), ("%A?100.0", "%A?100.0"), ("%A?30é", "%A?30é"),
    ("%A?30.5.6, x", "%A?30.5.6"), ("%A?30.5. x", "%A?30.5"), ("(%A?05:1.2)", "%A?05"), ("%A?1e5", "%A?1e5"),
])
def test_malformed_grammar(text, token):
    m = parser._TOKEN.search(text)
    assert m.group(0) == token and m.group(7) is None and m.group(8) == token[3:]
    assert not parser.has_chance_token(text)
    assert parser.token_names(text) == []
    assert parser.find_malformed(text) == [token]
    assert parser.find_unknown(text) == [] and parser.find_all_inactive(text, {"a": {"category": "A",
                                                                                   "active": False}}) == []


def test_literal_suffix_is_a_plain_category():
    # "?" not followed by a digit: plain %Category + literal text (section 43, unchanged).
    for suffix in ("?", "? x", "?.5"):
        assert run("%PHat" + suffix)[0] == "hat" + suffix
    assert run("%PHat?30. x", seed=next(s for s in range(50) if "hat" in run("%PHat?30", seed=s)[0]))[0] == "hat. x"
    assert run("~hat?30")[0] == "hat?30"


def test_100_always_and_frequency():
    assert all(run("x, %PHat?100", seed=s)[0] == "x, hat" for s in range(200))
    n = 4000
    for nn in (1, 30, 75):
        hits = sum(run(f"x, %PHat?{nn}", seed=s)[0] == "x, hat" for s in range(n))
        assert abs(hits / n - nn / 100) < 0.03, nn
    # both halves of the pool, with the right frequency, in a full prompt
    hits = [run("%PChar, %POutfit?30", no_nun(), s)[0] for s in range(n)]
    assert abs(sum(count(o, SHARED) for o in hits) / n - 0.3) < 0.03
    assert abs(sum("suit" in o for o in hits) / n - 0.15) < 0.03


# ---------------------------------------------------------------- unknown / empty pool

def test_unknown_and_inactive_stay_whole_without_roll():
    for prompt in ("%Nope?30", "%POff?30"):
        pk, ce = [], []
        assert engine.expand("a, " + prompt, BLOCKS, 1, picks=pk, chance_events=ce) == "a, " + prompt
        assert not decided("a, " + prompt, seed=1) and pk == [] and ce == []
    assert parser.preview_warnings("%POff?30, %POff", BLOCKS) == ([], ["POff"])
    assert parser.preview_warnings("%Nope?30, %Nope, ~zz", BLOCKS) == (["%Nope", "~zz"], [])
    assert parser.preview_warnings(run("%PHat?30, %POutfit?100")[0], BLOCKS) == ([], [])


# ---------------------------------------------------------------- 1. random block sets (prefilter test)
# (The v1 regression proofs against legacy_parser_v1 / legacy_parser_v2 were removed with the v1 engine,
# section 54 step 3d.)

def _random_blocks(r):
    """A random block set using every expansion feature; plus "loner", a banning block that no other
    block and no generated prompt can reach (its category CL is never referenced). Blocks b0-b2 are in
    CA, b3-b5 in CB, b6-b7 in CC; mostly a block's texts reference later blocks / categories only, so
    most expansions finish (a few reference anything, so cycles are compared too)."""
    names = [f"b{i}" for i in range(8)]
    cats = ["CA", "CB", "CC"]
    group = {n: cats[min(i // 3, 2)] for i, n in enumerate(names)}
    slots = [None, "outfit", "pose"]

    def item(i):
        k = r.random()
        loose = r.random() < 0.05
        later = names if loose else (names[i + 1:] or ["unknown"])
        later_cats = cats if loose else (cats[cats.index(group[names[i]]) + 1:] or ["Nope"])
        n = r.choice(later)
        if k < 0.3:
            return f"tag{r.randrange(20)}"
        if k < 0.5:
            return "~" + n
        if k < 0.7:
            return "%" + r.choice(later_cats + ["Nope"])
        if k < 0.8:
            return f"~{n}.s{r.randrange(3)}"
        if k < 0.9:
            return f"~{n}*{r.choice(['outfit', 'pose', 'none'])}"
        return r.choice(["~unknown", "~_~", "(x:1.2)", "~b0.", "%CA*"])

    def text(i, max_items):
        return ", ".join(item(i) for _ in range(r.randint(0, max_items)))

    blocks = {}
    for i, n in enumerate(names):
        b = {"category": group[n], "text": text(i, 3)}
        if r.random() < 0.3:
            b["weight"] = r.choice([0.5, 2, 3])
        if r.random() < 0.15:
            b["active"] = False
        if r.random() < 0.3:
            b["lora"] = f"<lora:{n}:0.7>"
        if r.random() < 0.6:
            subs = []
            for j in range(r.randint(1, 4)):
                s = {"name": f"s{j}", "text": text(i, 2), "mode": r.choice(["include", "exclude", "random"]),
                     "slot": r.choice(slots)}
                if s["mode"] == "random" and r.random() < 0.5:
                    s["chance"] = r.choice([10, 30, 80])
                subs.append(s)
            b["subs"] = subs
        if r.random() < 0.2:
            b["slot"] = r.choice(["outfit", "pose"])
        if r.random() < 0.15:
            b["bans"] = []  # empty list: same as no bans
        if r.random() < 0.1:
            b["bans"] = "~b1"  # broken stored value: ignored
        if r.random() < 0.1:
            b["bans"] = ["not a token", 3]  # only invalid entries: ignored
        blocks[n] = b
    blocks["loner"] = {"category": "CL", "text": "~b0, %CA, alone", "bans": ["~b0", "%CA", "%CB", "%CC"]}
    return blocks


PARTS = ["~b0", "~b1", "%CA", "%CB", "%CC", "~b2.s0", "~b3*outfit", "red hair", "~b4", "%Nope", "~b5.s1", "~b6*pose",
         "~b7", "%CA?", "%CB?0", "%CC?500", "%CA?30x", "%CB?30.5", "~b0?30", "(%CA:1.2)", "\n%CB\n", "~unknown?30",
         "why?", "[%CC, %CB]"]


def _prompt(r):
    return r.choice([", ", ",\n", " "]).join(r.choice(PARTS) for _ in range(r.randint(1, 5)))


def test_reaches_chance():
    b = blocks_with(
        t={"category": "T", "text": "~mid"}, mid={"category": "M", "text": "x", "subs": [
            {"name": "s", "text": "%PHat?5", "mode": "exclude", "slot": None}]},
        lo={"category": "L", "text": "x", "lora": "<lora:%PHat?5:1>"},
        ad={"category": "L", "text": "x", "adetailer": ["%PHat?5", "", "", ""]},
        bad="broken", bad2={"category": "T", "text": 5})
    for prompt in ("%PHat?5", "%Nope?5", "~t", "%T", "~mid.s", "%M", "%PHat?0"):
        assert bans.reaches_chance(prompt, b), prompt
    for prompt in ("%PHat", "~lo", "~ad", "%L", "~hat", "%PHat?05", "%PHat?150", "", "~bad"):
        assert not bans.reaches_chance(prompt, b), prompt
    assert not bans.reaches_chance(None, b) and not bans.reaches_chance("%A?5", None)


# ---------------------------------------------------------------- 2. roll

def test_lost_token_is_silent_without_ban_event():
    seed = next(s for s in range(50) if run("a, %POutfit?50, b", seed=s)[3][0]["state"] == "lost")
    out, pk, us, ce, ev = run("a, %POutfit?50, b", seed=seed)
    assert out == "a, b" and us == [] and ev == []
    assert pk == [{"kind": "category", "category": "POutfit", "block": None, "silenced": True, "chance_lost": True}]
    assert picks.summary(pk, []) == ""


def test_forced_category_does_not_roll():
    for seed in range(30):
        assert engine.expand("%PHat?1, x", BLOCKS, seed, forced={"PHat": "hat"}) == "hat, x"
        assert not decided("%PHat?1, x", seed=seed, forced={"PHat": "hat"})
    # a forced block that does not exist: normal roll
    outs = {engine.expand("%PHat?50", BLOCKS, s, forced={"PHat": "zz"}) for s in range(50)}
    assert outs == {"hat", ""}


def test_won_pick_uses_the_ban_filtered_pool():
    b = blocks_with(no={"category": "X", "text": "no", "bans": ["~maid"]})
    reported = 0
    for seed in range(50):
        out, pk, _, _, ev = run("%POutfit?100, ~no", b, seed)
        # Engine v2: "kept out" is reported only when the ban changed the pick (maid ranked first).
        assert pk[0]["block"] == "suit" and [e["kind"] for e in ev] in ([], ["kept_out"])
        reported += bool(ev)
    assert reported > 5


# ---------------------------------------------------------------- 3. slots

@pytest.mark.parametrize("prompt", ["%PChar, %POutfit?30", "%POutfit?30, %PChar", "~saber, %POutfit?30",
                                    "%POutfit?30, ~saber", "%POutfit?30, %PChar, %POutfit?60", "%PChar\n%POutfit?50"])
def test_never_two_blocks_of_a_slot(prompt):
    b = no_nun()
    won = 0
    for seed in range(500):
        out, pk, *_ = run(prompt, b, seed)
        assert count(out, SHARED) + count(out, OWN) == 1, (seed, out)
        won += count(out, SHARED)
    assert 50 < won < 450


def test_other_subs_of_the_character_stay():
    assert run("~rin, %POutfit?100", seed=1)[0].startswith("rin, bow, ")


def test_plain_category_pick_occupies():
    # Engine v2 (design notes 54, Tier 1): a plain %Category pick whose block has a slot occupies it, so
    # saber's own Outfit sub is skipped (v1: a plain pick never occupied).
    for seed in range(20):
        out = run("~saber, %POutfit", seed=seed)[0]
        assert "own armor" not in out and count(out, SHARED) == 1
        out = run("~saber, %POutfit, %PHat?100", seed=seed)[0]  # same with a chance token in the prompt
        assert "own armor" not in out and count(out, SHARED) == 1


@pytest.mark.parametrize("prompt", ["~maid, %POutfit?100", "%POutfit?100, ~maid", "~saber.armor, %POutfit?100",
                                    "%POutfit?100, ~saber*Outfit", "~maid, ~saber, %POutfit?100"])
def test_explicit_call_drops_the_chance_pick(prompt):
    for seed in range(30):
        out, pk, us, ce, _ = run(prompt, seed=seed)
        assert "suit" not in out and not (out.count("maid dress") > 1)
        entry = [p for p in pk if p["kind"] == "category"]
        assert entry == [{"kind": "category", "category": "POutfit", "block": None, "silenced": True,
                          "chance_lost": True}]
        assert ce[0]["state"] == "dropped" and "category" not in [u["via"] for u in us]


def test_drop_at_the_draw_takes_no_redraw_and_its_bans_are_inactive():
    b = blocks_with()
    b["maid"]["bans"] = b["suit"]["bans"] = ["%PHat"]
    assert engine.expand("~saber.armor, %POutfit?100, %PHat", b, 3) == "own armor, hat"


def test_earlier_chance_pick_wins_the_slot():
    b = no_nun()
    for seed in range(50):
        out, pk, _, ce, _ = run("%POutfit?100, %POutfit?100, ~saber", b, seed)
        assert pk[0]["block"] and pk[1].get("chance_lost")
        assert [e["state"] for e in ce] == ["won", "dropped"]
        assert out == b[pk[0]["block"]]["text"] + f", <lora:{pk[0]['block']}:1>, saber"


def test_own_slot_exception():
    b = blocks_with()
    del b["suit"]
    b["maid"]["subs"] = [{"name": "apron", "text": "apron", "mode": "include", "slot": "Outfit"}]
    assert run("%POutfit?100, ~saber", b)[0] == "maid dress, apron, <lora:maid:1>, saber"


def test_block_without_slot_occupies_nothing():
    assert run("%PHat?100, ~saber")[0] == "hat, saber, own armor"


def test_slot_is_checked_again_after_the_fix_up():
    # a1 (no slot) is picked by the first token, the pose on the right bans it -> redrawn to a2 (slot Outfit);
    # the second chance pick (maid / suit) took Outfit at its draw -> dropped after the fix-up.
    b = blocks_with(a1={"category": "PA", "text": "a one", "weight": 100},
                    a2={"category": "PA", "text": "a two", "slot": "Outfit", "weight": 0.01},
                    pose={"category": "PPose", "text": "pose", "bans": ["~a1"]})
    out, pk, _, ce, _ = run("%PA?100, %POutfit?100, %PPose, ~saber", b)
    assert out == "a two, pose, saber"
    assert [e["state"] for e in ce] == ["won", "dropped"] and pk[1]["chance_lost"]
    assert [e["takes"] for e in ce] == [True, False]
    # ... and an explicit call in that slot drops the redrawn pick.
    out, pk, *_ = run("%PA?100, %PPose, ~saber.armor", b)
    assert out == "pose, own armor" and pk[0]["chance_lost"]


def test_bans_of_a_pick_dropped_after_the_fix_up_are_inactive():
    b = blocks_with(a1={"category": "PA", "text": "a one", "weight": 100},
                    a2={"category": "PA", "text": "a two", "slot": "Outfit", "weight": 0.01, "bans": ["~hat"]},
                    pose={"category": "PPose", "text": "pose", "bans": ["~a1"]})
    assert run("%PA?100, %PPose, ~saber.armor, ~hat", b)[0] == "pose, own armor, hat"
    b["maid"]["bans"] = b["suit"]["bans"] = ["~hat"]
    b["a2"].pop("bans")
    # The outfit pick bans ~hat in the selection pass, is dropped after the fix-up -> ~hat is used.
    assert run("%PA?100, %POutfit?100, %PPose, ~hat", b)[0] == "a two, pose, hat"


def test_plain_set_argument():
    b = blocks_with()
    out = engine.expand("%POutfit?100, ~saber", b, 0, occupied={"Outfit"})
    assert out == "saber"
    out = engine.expand("%POutfit?100, ~saber", b, 0, occupied={"pose"})
    assert "own armor" not in out and count(out, SHARED) == 1


# ---------------------------------------------------------------- 4. bans

@pytest.mark.parametrize("prompt", ["~nun, %POutfit?100", "%POutfit?100, ~nun", "%POutfit?60, ~nun"])
def test_banning_explicit_character_keeps_its_outfit(prompt):
    for seed in range(60):
        out, pk, _, ce, _ = run(prompt, seed=seed)
        assert out == "nun, own habit"
    assert run("%POutfit?100, ~nun")[1] == [{"kind": "category", "category": "POutfit", "block": None, "silenced": True}]


@pytest.mark.parametrize("prompt", ["%PChar, %POutfit?100", "%POutfit?100, %PChar", "%PHat, %POutfit?50, %PChar"])
def test_banning_picked_character_keeps_its_outfit(prompt):
    seen = set()
    for seed in range(300):
        out, pk, *_ = run(prompt, seed=seed)
        assert count(out, SHARED) + count(out, OWN) == 1, out
        if "nun" in out:
            assert "own habit" in out
            seen.add(seed)
    assert len(seen) > 50


def test_banned_by_a_redrawn_pick_on_the_left_occupies_nothing():
    # %PLead: lead1 is banned by the pose -> redrawn to lead2, whose bans apply from its place rightwards:
    # the outfit pick is silenced at the expansion and must not occupy the slot.
    b = blocks_with(lead1={"category": "PLead", "text": "lead one", "weight": 100},
                    lead2={"category": "PLead", "text": "lead two", "weight": 0.01, "bans": ["%POutfit"]},
                    pose={"category": "PPose", "text": "pose", "bans": ["~lead1"]})
    out, pk, _, ce, _ = run("%PLead, %POutfit?100, %PPose, ~saber", b)
    assert out == "lead two, pose, saber, own armor"
    assert ce[0]["state"] == "banned" and not ce[0]["takes"] and "chance_lost" not in pk[1]


def test_ban_met_in_a_nested_text_frees_the_slot():
    # v1 known limit (silenced too late, the slot stayed occupied) is gone in engine v2 (design notes 54):
    # the whole scope is solved together, a silenced chance pick occupies nothing.
    b = blocks_with(scene={"category": "S", "text": "~nun"})
    for seed in range(10):
        out, _, _, ce, _ = run("~scene, %POutfit?100, ~saber", b, seed)
        assert out == "nun, own habit, saber, own armor"
        assert ce[0]["state"] == "banned" and not ce[0]["takes"]
        assert chance.chance_lines(ce) == ["\U0001f3b2 %POutfit?100: silenced by a ban"]


def test_fuzz_slots_and_determinism():
    r = random.Random(5)
    for _ in range(150):
        b = {}
        for i in range(12):
            cat = f"C{i % 4}"
            b[f"n{i}"] = {"category": cat, "text": f"t{i}"}
            if r.random() < 0.6:
                b[f"n{i}"]["slot"] = r.choice(["p", "q"])
            if r.random() < 0.5:
                b[f"n{i}"]["bans"] = r.sample([f"~n{r.randrange(12)}", f"%C{r.randrange(4)}"], r.randint(1, 2))
            if r.random() < 0.4:
                b[f"n{i}"]["subs"] = [{"name": "s", "text": f"u{i}", "mode": "include", "slot": r.choice(["p", "q"])}]
        prompt = ", ".join(r.choice(["%C0?60", "%C1?100", "%C2?30", "%C3?90", "%C0", "~n1", "~n2", "%C3"])
                           for _ in range(r.randint(1, 6)))
        for seed in range(8):
            first = run(prompt, b, seed)
            assert run(prompt, b, seed) == first
            out, pk, us, ce, _ = first
            assert "\x00" not in out and ",," not in out.replace(" ", "")
            taken = [e["slot"] for e in ce if e["state"] == "won" and e["slot"]]
            assert len(taken) == len(set(taken))
            for e in ce:  # no automatic sub-block of another block in a taken slot
                if e["state"] == "won" and e["slot"]:
                    assert e["takes"]
                    for n, blk in b.items():
                        if n != e["block"] and blk.get("subs") and blk["subs"][0]["slot"] == e["slot"]:
                            assert f"u{n[1:]}" not in out.split(", ")
            assert len(pk) == sum(s == "%" for s, _ in parser.token_names(prompt))


# ---------------------------------------------------------------- 5. deeper texts

def test_nested_token_inserts_or_nothing_and_records_nothing():
    # Engine v2 (design notes 54, Tier 2 at any depth): a won nested chance pick occupies its slot (v1: never),
    # so saber's own armor goes when the outfit is drawn. Nested tokens record no picks / chance events.
    b = blocks_with(scene={"category": "S", "text": "park, %POutfit?50, day"},
                    parent={"category": "S2", "text": "p", "subs": [
                        {"name": "s", "text": "%PHat?50", "mode": "include", "slot": None}]})
    won = 0
    for seed in range(400):
        out, pk, _, ce, _ = run("~scene, ~saber", b, seed)
        assert count(out, SHARED) + count(out, OWN) == 1 and pk == [] and ce == []
        assert out.startswith("park, ") and ", day, saber" in out
        won += count(out, SHARED)
        assert run("~parent", b, seed)[0] in ("p", "p, hat")
    assert 150 < won < 250
    assert {run("~parent", b, s)[0] for s in range(30)} == {"p", "p, hat"}


def test_nested_forced_does_not_roll():
    b = blocks_with(scene={"category": "S", "text": "%PHat?1"})
    assert engine.expand("~scene", b, 0, forced={"PHat": "hat"}) == "hat"
    assert not decided("~scene", b, forced={"PHat": "hat"})


def test_adetailer_texts():
    # forced category: no roll; others roll when reached; never a slot.
    def resolve(text, seed, forced, initial=None):
        return adetailer.resolve_text(text, BLOCKS, seed, forced, initial, block="facer", tab=0)

    for seed in range(40):
        assert resolve("face, %PHat?1", seed, {"PHat": "hat"}) == "face, hat"
        assert resolve("%POutfit?100, ~saber", seed, {}).endswith("saber, own armor")
        assert resolve("face, %PHat?50, x", seed, {}) in ("face, x", "face, hat, x")
        # Section 54: the roll is keyed in the text's own scope ad/all/{block}/tab{t} (no stream order).
        won = rng.roll(seed, rng.key("ad", "all", "facer", "tab0", "chance", "PHat#0"), 50)
        assert resolve("%PHat?50 ~hat, %PChar.", seed, {}).startswith("hat hat, ") == won
    assert {resolve("%PHat?50", s, {}) for s in range(40)} == {"", "hat"}
    # initial ban set
    assert resolve("face, %PHat?100", 0, {}, {"x": ["~hat"]}) == "face"
    assert resolve("face, %PHat?100", 0, {"PHat": "hat"}, {"x": ["%PHat"]}) == "face"
    assert resolve("%POutfit?100", 0, {}, {"x": ["~maid"]}) == "suit"
    b = blocks_with(facer={"category": "F", "text": "f", "adetailer": ["%PHat?50", "", "", ""]})
    adds = {tuple(adetailer.image_additions(b, [{"block": "facer", "via": "block", "depth": 0}], s)[0])
            for s in range(40)}
    assert adds == {(), (("facer", "hat"),)}


def test_adetailer_text_uses_the_main_pick():
    b = blocks_with(facer={"category": "F", "text": "f", "adetailer": ["wearing %POutfit?1", "", "", ""]})
    for seed in range(30):
        _, pk, us, _, _ = run("~facer, %POutfit?100", b, seed)
        assert (("facer", "wearing " + b[pk[0]["block"]]["text"])
                in adetailer.image_additions(b, us, seed)[0])


def test_lost_pick_has_no_lora_use_or_adetailer_text():
    lost = won = 0
    for seed in range(200):
        out, pk, us, ce, _ = run("~saber, %POutfit?50", seed=seed)
        adds = adetailer.image_additions(BLOCKS, us, seed)[0]
        if ce[0]["state"] == "lost":
            lost += 1
            assert out == "saber, own armor" and [u["block"] for u in us] == ["saber"] and adds == []
        else:
            won += 1
            name = pk[0]["block"]
            assert f"<lora:{name}:1>" in out and adds == [(name, name + " face")]
    assert lost > 60 and won > 60
    out, _, us, _, _ = run("~saber.armor, %POutfit?100")  # dropped
    assert "<lora" not in out and [u["block"] for u in us] == ["saber"]


# ---------------------------------------------------------------- 6. cleaning

LOST = blocks_with(nun3={"category": "X", "text": "n", "bans": ["%POutfit"]})


@pytest.mark.parametrize("prompt, want", [
    ("a, %H?1, b", "a, b"), ("%H?1, a", "a"), ("a, %H?1", "a"), ("%H?1", ""), ("a, (%H?1:1.2), b", "a, b"),
    ("a, ((%H?1)), [%H?1:0.5], b", "a, b"), ("a, (%H?1, red:1.2), b", "a, (red:1.2), b"), ("%H?1, %H?1, a", "a"),
    ("a,\n%H?1,\nb", "a,\nb"), ("a,\n%H?1\nb", "a,\nb"), ("a\n%H?1\nb", "a\nb"), ("a,\n%H?1", "a"), ("a\n%H?1", "a"),
    ("%H?1\na", "a"), ("%H?1,\na", "a"), ("a,\n%H?1, %H?1\nb", "a,\nb"), ("a,\n%H?1\n%H?1\nb", "a,\nb"),
    ("a,\n(%H?1:1.3)\nb", "a,\nb"), ("a\n%H?1,\nb", "a\nb"), ("a\n, %H?1\n, b", "a\n, b"), ("a,\n%H?1\n%H?1", "a"),
    ("a,\n%H?1, b", "a, b"), ("a, %H?1,\nb", "a,\nb"), ("a BREAK\n%H?1\nb", "a BREAK\nb"),
    # next to words: only the token and one space go
    ("1girl, %H?1 dress, x", "1girl, dress, x"), ("a, b %H?1, c", "a, b, c"), ("dress %H?1\nx", "dress\nx"),
    ("a, (%H?1 hat:1.1), b", "a, (hat:1.1), b"), ("a, (hat %H?1:1.1), b", "a, (hat:1.1), b"),
    ("%H?1 dress", "dress"), ("x %H?1", "x"), ("a %H?1 b", "a b"), ("a %H?1 %H?1 b, c", "a b, c"),
    ("a,\n%H?1 dress\nb", "a,\ndress\nb"), ("%H?1, %H?1 dress", "dress"), ("a %H?1, %H?1, b", "a, b"),
    ("a,%H?1 dress", "a, dress"), ("a, %H?1 (x:1.2), b", "a, (x:1.2), b"), ("(x) %H?1, b", "(x), b"),
    ("a, (red, %H?1:1.2), b", "a, (red:1.2), b"), ("[%H?1:b:0.5]", "[:b:0.5]"), ("a, %H?1-x", "a, -x"),
    ("a, (%H?1:1.2) dress, b", "a, dress, b"), ("a  %H?1\n", "a \n"),
])
def test_lost_tokens_leave_a_clean_prompt(prompt, want):
    b = {"h": {"category": "H", "text": "h"}}
    seed = next(s for s in range(99999) if _all_lost(s))
    assert engine.expand(prompt, b, seed) == want
    # Pin removes lost tokens the same way.
    pk = []
    engine.expand(prompt, b, seed, picks=pk)
    assert picks.pin_prompt(prompt, pk, b) == (want, len(pk))


def _all_lost(seed):
    # The first five %H?1 tokens of a prompt (keys pos/main/chance/H#k, section 54) all lose with `seed`.
    return not any(rng.roll(seed, rng.key("pos", "main", "chance", f"H#{k}"), 1) for k in range(5))


def test_nested_lost_token_next_to_words():
    b = {"h": {"category": "H", "text": "h"}, "wrap": {"category": "W", "text": "%H?1"},
         "d": {"category": "W", "text": "%H?1 dress"}}
    # A seed for which ~wrap and ~d alone lose their roll; their keys are the same in the longer prompt
    # (T/block/wrap#0, T/block/d#0), so they lose there too.
    seed = next(s for s in range(99999)
                if engine.expand("~wrap", b, s) == "" and engine.expand("~d", b, s) == "dress")
    assert engine.expand("a, ~wrap dress, ~d, b", b, seed) == "a, dress, dress, b"


def test_prefilter_skips_the_walk_and_is_exact(monkeypatch):
    def walk_result(prompt, blocks):
        return any(t is not None and parser.has_chance_token(t) for _, t in bans._reached(prompt, blocks))

    r = random.Random(8)
    seen = set()
    for _ in range(200):
        blocks = _random_blocks(r)
        if r.random() < 0.7:
            b = r.choice([x for x in blocks.values() if isinstance(x, dict)])
            if r.random() < 0.5 and b.get("subs"):
                b["subs"][-1]["text"] = "%CA?20"
            else:
                b["text"] = r.choice(["%CA?20", "%CA?0", "%CA?05", "why?", "~b1?30"])
        prompt = _prompt(r) + r.choice(["", "", ", %CB?5"])
        seen.add(walk_result(prompt, blocks))
        assert bans.reaches_chance(prompt, blocks) == walk_result(prompt, blocks)
    assert seen == {True, False}

    def no_walk(*a):
        raise AssertionError("walked")

    monkeypatch.setattr(bans, "_reached", no_walk)
    plain = {**blocks_with(), "bad": 3, "b2": {"category": "C", "text": None, "subs": ["x", {"text": 4}]},
             "q": {"category": "Q", "text": "why? %PHat?05", "lora": "%PHat?5",
                   "subs": [{"name": "s", "text": "?30", "mode": "include", "slot": None}]}}
    assert not bans.reaches_chance("%PChar, %PHat, ~q", plain)
    assert bans.reaches_chance("%PHat?5", plain)


def test_nested_only_lost_text_cleans_the_parent_separator():
    b = {"h": {"category": "H", "text": "h"}, "wrap": {"category": "W", "text": "%H?1"}}
    seed = next(s for s in range(99999) if engine.expand("~wrap", b, s) == "")
    assert engine.expand("a, ~wrap, b", b, seed) == "a, b"


# ---------------------------------------------------------------- 7. apply_bans=False

def test_cycle_checks_always_expand_without_roll():
    assert engine.expand("%PHat?1, ~saber", BLOCKS, 0, apply_bans=False) == "hat, saber, own armor"
    assert not decided("%PHat?1, ~saber", apply_bans=False)  # no roll; a one-block pool is no decision
    b = {"a": {"category": "A", "text": "~b"}, "b": {"category": "B", "text": "%A?1"}}
    with pytest.raises(parser.BlockCycleError):
        engine.expand("~a", b, 0, apply_bans=False)
    _, err = create.build_new_block(b, "c", "C", "~a")
    assert err and "Not saved" in err
    assert "cycle" in {f["kind"] for f in health.report(b)}


# ---------------------------------------------------------------- 8. picks / pin

def test_pin_won_lost_and_banned():
    won = {"kind": "category", "category": "POutfit", "block": "maid"}
    lost = {"kind": "category", "category": "POutfit", "block": None, "silenced": True, "chance_lost": True}
    banned = {"kind": "category", "category": "POutfit", "block": None, "silenced": True}
    # Design notes 54.8 (3) / 54.11 R6: a ban-silenced pick removes its token with its own separator.
    for pk, want in (([won], ("a, ~maid, b", 1)), ([lost], ("a, b", 1)), ([banned], ("a, b", 1)),
                     ([], ("a, %POutfit?30, b", 0))):
        assert picks.pin_prompt("a, %POutfit?30, b", pk, BLOCKS) == want
    # A lost pick meeting a plain token (edited prompt): consumed, left alone; the rest stays aligned.
    assert picks.pin_prompt("%POutfit, %POutfit?30", [lost, won], BLOCKS) == ("%POutfit, ~maid", 1)
    assert picks.pin_response("%POutfit?30, x", [lost], BLOCKS, True) == {
        "prompt": "x", "replaced": 1, "available": 1, "generated": True}


def test_pin_fifo_mixes_plain_and_chance_tokens():
    prompt = "%POutfit, (%POutfit?50:1.1), %PHat?50, %POutfit, %POutfit?50, %POff?30, %PHat"
    tokens = [m for m in parser._TOKEN.finditer(prompt) if m.group(6) != "POff"]
    for seed in range(100):
        pk = []
        engine.expand(prompt, BLOCKS, seed, picks=pk)
        assert [p["category"] for p in pk] == [m.group(6) for m in tokens]
        for p, m in zip(pk, tokens):
            assert not (p.get("chance_lost") and m.group(7) is None)
        pinned, n = picks.pin_prompt(prompt, pk, BLOCKS)
        assert n == len(pk)
        assert parser.token_names(pinned) == (
            [("~", p["block"]) for p in pk[:-1] if p["block"]] + [("%", "POff"), ("~", pk[-1]["block"])])


def test_pinned_prompt_gives_the_same_text():
    for seed in range(60):
        out, pk, *_ = run("%POutfit?50, %PChar, %PHat?50", no_nun(), seed)
        pinned, _ = picks.pin_prompt("%POutfit?50, %PChar, %PHat?50", pk, no_nun())
        assert engine.expand(pinned, no_nun(), 0) == out


# ---------------------------------------------------------------- 9. side systems

def test_rename_keeps_the_suffix_and_references_see_it():
    text = "%POutfit?30, (%POutfit?100:1.2), %POutfit, %POutfitX?30, %POutfit?30x, ~POutfit"
    assert parser.rename_token(text, "%", "POutfit", "PWear") == (
        "%PWear?30, (%PWear?100:1.2), %PWear, %POutfitX?30, %PWear?30x, ~POutfit")
    assert parser.rename_sub_tokens("%A?30, ~a.b", "a", {"b": "c"}) == "%A?30, ~a.c"
    assert parser.rename_token("%A?30, ~a", "~", "a", "z") == "%A?30, ~z"
    assert parser.references("x, %POutfit?30", "%", "POutfit")
    b = blocks_with(scene={"category": "S", "text": "%POutfit?30", "adetailer": ["%POutfit?5", "", "", ""],
                           "subs": [{"name": "s", "text": "%POutfit?7", "mode": "include", "slot": None}]})
    assert "scene" in suggest.users_of(b, "%", "POutfit")
    new, _, _ = bulk.rename_category(b, "POutfit", "PWear")
    assert new["scene"]["text"] == "%PWear?30" and new["scene"]["adetailer"][0] == "%PWear?5"
    assert new["scene"]["subs"][0]["text"] == "%PWear?7"


def test_replace_tokens_with_chance():
    seen = []
    assert parser.replace_tokens("%A?30 %A?x ~b", lambda *a: seen.append(a), with_chance=True) == "%A?30 %A?x ~b"
    assert seen == [("%", "A", None, None, 30), ("%", "A", None, None, None), ("~", "b", None, None, None)]
    assert parser.replace_tokens("%A?30.", lambda s, n, sub, slot: "Z") == "Z."


def test_health_knows_the_suffix():
    b = blocks_with(s={"category": "S", "text": "%Nope?30, %Nope, %POff?20, %PHat?10"},
                    own={"category": "Own", "text": "%Own?10"})
    found = [(f["kind"], f["block"]) for f in health.report(b)]
    assert found.count(("unknown_ref", "s")) == 1 and found.count(("all_inactive_ref", "s")) == 1
    assert ("self_category_ref", "own") in found


def test_bans_box_rejects_the_suffix():
    assert bans.parse_text("%POutfit?30")[1] is not None
    assert bans.parse_text("%POutfit") == (["%POutfit"], None)
    assert bans.block_bans({"bans": ["%POutfit?30"]}) == []


# ---------------------------------------------------------------- 10. preview

def test_preview_lines():
    b = blocks_with()
    del b["suit"]
    _, _, _, ce, _ = run("%POutfit?100, ~saber, %PHat?100, %Nope?30, ~rin", b)
    assert chance.chance_lines(ce) == ["\U0001f3b2 %POutfit?100: maid (takes slot Outfit)", "\U0001f3b2 %PHat?100: hat"]
    _, _, _, ce, _ = run("~maid, %POutfit?100")
    assert chance.chance_lines(ce) == ["\U0001f3b2 %POutfit?100: skipped, slot Outfit is taken"]
    _, _, _, ce, _ = run("%POutfit?1", seed=1)
    assert chance.chance_lines(ce) == ["\U0001f3b2 %POutfit?1: not drawn"]
    assert chance.chance_lines(None) == []


def test_recording_never_changes_the_result():
    for seed in range(50):
        assert engine.expand("%POutfit?50, %PChar", BLOCKS, seed) == run("%POutfit?50, %PChar", seed=seed)[0]


# ---------------------------------------------------------------- Generate

class FakeP:
    def __init__(self, prompt, n):
        self.prompt, self.negative_prompt = prompt, ""
        self.n_iter, self.batch_size, self.iteration = 1, n, 0
        self.extra_generation_params = {}
        self.all_prompts, self.all_negative_prompts = [prompt] * n, ["%PHat?50, bad"] * n
        self.all_hr_prompts, self.all_hr_negative_prompts = [prompt] * n, ["%PHat?50, bad"] * n


def test_generate_hires_list_and_infotext(monkeypatch):
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})
    n = 40
    results = []
    for _ in range(2):
        p = FakeP("%PHat, %PChar, %POutfit?50", n)
        generate.process(p, "txt2img", (7, False), lambda: BLOCKS, hook_ready=lambda: False, log=lambda *a: None)
        assert p.all_hr_prompts == p.all_prompts and p.all_hr_negative_prompts == p.all_negative_prompts
        assert {x for x in p.all_negative_prompts} == {"bad", "hat, bad"}
        results.append(p.all_prompts)
        info = p.extra_generation_params[generate.PICKS_INFOTEXT_KEY]
        for i in range(n):
            assert ("POutfit=" in info.value_at(i)) == bool(count(p.all_prompts[i], SHARED))
        assert len(state.last_picks["txt2img"]) == 3
    assert results[0] == results[1]
    assert len({bool(count(o, SHARED)) for o in results[0]}) == 2
