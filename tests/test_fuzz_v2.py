"""Design notes 54.3 "Tests:" (step 5): property / fuzz tests of randomness engine v2 through the PUBLIC
callers (pb_core.expansion, pb_core.picks, pb_core.adetailer, pb_core.ad_regions, pb_core.generate), not
the engine internals. What is new here compared with tests/test_engine.py / test_engine_lines.py /
test_chance_token.py (which fuzz engine.expand / expand_lines directly):
  a. Pin invariance INCLUDING the ADetailer texts (whole-prompt additions and Couple region plans);
  b. ban / slot fixpoint properties on the runtime path (no ban violation, one holder through Tier 2 and
     automatic sub-blocks, termination on ban cycles with Couple lines and ADetailer texts, order
     independence on ban DAGs);
  c. determinism and scope independence through generate.process (negative / ADetailer never move the
     positive picks);
  d. golden v2 vectors through the public callers (the rng: 2 key grammar contract).
Pure: no data/ folder is touched (the autouse fixture redirects storage anyway)."""

import copy
import itertools
import json
import random

import pytest

from pb_core import ad_regions, adetailer, engine, expansion, generate, picks, state, storage
from pb_core import bans as ban_rules


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


def sub(name, text, mode="include", slot=None, **kw):
    return {"name": name, "text": text, "mode": mode, "slot": slot, **kw}


def ad(*texts):
    return list(texts) + [""] * (adetailer.TABS - len(texts))


# A rich block set: weights, LoRAs, ADetailer texts with %Cat / %Cat?NN / ~x*slot, slotted blocks, include /
# random / exclude sub-blocks (slot-less and slotted), nested blocks, a structural (multi-line) pose, and a
# cycle-free ban graph (angry -> Bunny -> Ninja -> happy / Snowman; Kindred -> Kiss, %PEmo; cap -> %PPose,
# i.e. ancestor bans when a pose draws cap). Slotted sub-block texts reach no banner (they are solved late,
# design notes 54.8 (1), and may not silence earlier tokens).
def fuzz_blocks():
    return {
        "Alice": {"category": "PChar", "text": "alice", "lora": "<lora:alice:1>",
                  "adetailer": ad("blue eyes, %PEmo", "", "alice hands, %PAcc?50"),
                  "subs": [sub("dress", "ALICE_DRESS", "include", "Outfit"),
                           sub("armor", "ARMOR", "random", "Outfit"),
                           sub("cape", "cape, ~hat", "random", None, chance=40)]},
        "Bella": {"category": "PChar", "text": "bella", "weight": 2,
                  "adetailer": ad("green eyes, %PEmo, ~Bella*Look"),
                  "subs": [sub("outfit", "BELLA_DRESS", "include", "Outfit"),
                           sub("freckles", "freckles", "exclude", "Look"), sub("mole", "mole", "exclude", "Look"),
                           sub("blush", "blush, %PEmo?50", "random")]},
        "Ninja": {"category": "PChar", "text": "ninja", "bans": ["~happy", "~Snowman"],
                  "adetailer": ad("mask face, %PEmo?50")},
        "Kindred": {"category": "PChar", "text": "kindred, mask", "bans": ["~Kiss", "%PEmo"],
                    "adetailer": ad("kindred mask, %PEmo")},
        "Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit", "lora": "<lora:maid:1>"},
        "Bunny": {"category": "POutfit", "text": "bunny", "slot": "Outfit", "bans": ["~Ninja"]},
        "Swimsuit": {"category": "POutfit", "text": "swimsuit", "slot": "Outfit", "adetailer": ad("", "wet skin")},
        "happy": {"category": "PEmo", "text": "smile"},
        "sad": {"category": "PEmo", "text": "frown"},
        "angry": {"category": "PEmo", "text": "angry", "weight": 3, "bans": ["~Bunny"]},
        "hat": {"category": "PAcc", "text": "hat", "slot": "Head"},
        "cap": {"category": "PAcc", "text": "cap", "slot": "Head", "bans": ["%PPose"]},
        "Hug": {"category": "PPose", "text": "hug, %PChar, %PEmo?50"},
        "Kiss": {"category": "PPose", "text": "kiss, %PChar, ~Swimsuit"},
        "Sit": {"category": "PPose", "text": "sitting"},
        "Dance": {"category": "PPose", "text": "dance, %POutfit?50, %PAcc"},
        "Duo": {"category": "PDuo", "text": "duo\n%PChar, %PEmo\n%PChar, %PEmo?30"},
        "Snowman": {"category": "Costume", "text": "snowman", "slot": "Outfit"},
    }


TOKENS = ["%PChar", "%PChar", "%POutfit", "%POutfit?30", "%POutfit?0", "%POutfit?100", "%PEmo", "%PEmo?50",
          "%PPose", "%PAcc", "%PAcc?100", "%PDuo", "~Alice", "~Bella", "~Ninja", "~Snowman", "~Alice*Outfit",
          "~Bella*Look", "~Alice.armor", "~Kindred", "~Hug", "~Bunny", "~Duo", "plain tag"]


def single_prompt(r):
    return ", ".join(r.choice(TOKENS) for _ in range(r.randint(1, 6)))


def couple_prompt(r):
    """(prompt, couple dict) with 1..3 template lines (a pose may add more)."""
    lines = []
    for i in range(r.choice([1, 2, 3, 3])):
        toks = [f"tag{i}"] + [r.choice(TOKENS) for _ in range(r.randint(0, 3))]
        r.shuffle(toks)
        lines.append(", ".join(toks))
    return "\n".join(lines), {"separator": "\n", "background": r.choice(["first", "last", None])}


def generate_like(prompt, blocks, seed, couple=None):
    """What Generate computes for one image (generate.process: picks.expand_recorded, store_adetailer_additions,
    store_region_plans): (expansion.Positive, whole-prompt ADetailer additions, region plan or None)."""
    r = picks.expand_one(prompt, blocks, seed, couple)
    adds = adetailer.image_additions(blocks, r.uses, seed, occupied=r.occupied)
    plan = ad_regions.image_plan(blocks, r.structure, r.text, seed) if couple else None
    return r, adds, plan


def plan_view(plan):
    return None if plan is None else (plan.bases, plan.additions, plan.loras)


def violations(names, blocks, banners=None):
    banners = names if banners is None else banners
    return [(a, c) for a in banners for c in names
            if a != c and ban_rules.covers(ban_rules.block_bans(blocks[a]), c, blocks[c])]


# ---------------------------------------------------------------- a. Pin invariance incl. ADetailer

def test_pin_invariance_with_adetailer_single_scope():
    b = fuzz_blocks()
    replaced = with_ad = 0
    for seed in range(300):
        prompt = single_prompt(random.Random(seed * 7919))
        r, adds, _ = generate_like(prompt, b, seed)
        pinned, n = picks.pin_prompt(prompt, r.picks, b)
        replaced += n
        r2, adds2, _ = generate_like(pinned, b, seed)
        assert r2.text == r.text, (seed, prompt, pinned)
        assert adds2 == adds, (seed, prompt, pinned)
        with_ad += any(adds)
    assert replaced > 300 and with_ad > 150  # the fuzz really pins things and really has ADetailer texts


def test_pin_invariance_with_adetailer_couple_lines():
    b = fuzz_blocks()
    regions = replaced = 0
    for seed in range(250):
        prompt, couple = couple_prompt(random.Random(seed * 104729))
        r, adds, plan = generate_like(prompt, b, seed, couple)
        pinned, n = picks.pin_prompt(prompt, r.picks, b)
        replaced += n
        r2, adds2, plan2 = generate_like(pinned, b, seed, couple)
        assert r2.text == r.text, (seed, prompt, pinned)
        assert r2.structure["kind"] == r.structure["kind"]
        assert adds2 == adds and plan_view(plan2) == plan_view(plan), (seed, prompt, pinned)
        regions += plan is not None
    assert regions > 80 and replaced > 200


# ---------------------------------------------------------------- b. ban / slot fixpoint

def test_no_ban_violation_and_one_holder_through_tier2_and_automatic_subs():
    b = fuzz_blocks()
    won_slot = auto_checked = 0
    for seed in range(400):
        prompt = single_prompt(random.Random(seed * 31337))
        r = expansion.expand_positive(prompt, b, seed)
        assert violations([u["block"] for u in r.uses], b) == [], (seed, prompt, r.text)
        # Tier 2: a won %Cat?NN that takes a slot is its only holder (no Tier-1 holder, no second ?NN).
        for e in r.chance_events:
            if e["state"] == "won" and e.get("slot"):
                assert e["takes"] and r.occupied[e["slot"]] == {(e["block"], None)}, (seed, prompt, r.occupied)
                won_slot += 1
        # Tier 3: an automatic slotted sub-block only when no OTHER occupier holds its slot (own-slot exception).
        drawn = {(p["name"], p["sub"]) for p in r.picks if p.get("kind") == "slot"}
        for parent, name in r.trace:
            s = next(x for x in b[parent]["subs"] if x["name"] == name)
            if s["slot"] is None or (parent, name) in drawn:
                continue
            auto_checked += 1
            assert r.occupied.get(s["slot"], set()) <= {(parent, None)}, (seed, prompt, parent, name, r.occupied)
    assert won_slot > 40 and auto_checked > 100


def test_no_ban_violation_per_couple_line():
    b = fuzz_blocks()
    for seed in range(200):
        prompt, couple = couple_prompt(random.Random(seed * 7))
        r = expansion.expand_positive(prompt, b, seed, couple=couple)
        if r.structure["kind"] != "regions":
            assert violations([u["block"] for u in r.uses], b) == [], (seed, prompt)
            continue
        bg = [u["block"] for line in r.structure["lines"] if line["role"] == "bg" for u in line["uses"]]
        for line in r.structure["lines"]:
            names = [u["block"] for u in line["uses"]]
            banners = names + (bg if line["role"] != "bg" else [])
            assert violations(names, b, banners) == [], (seed, prompt, line["text"])


def cyclic_blocks():
    b = {
        "A": {"category": "CA", "text": "a", "bans": ["~B"], "adetailer": ad("ad a, %CC")},
        "B": {"category": "CB", "text": "b", "bans": ["~A"], "adetailer": ad("ad b, %CA?50")},
        "A2": {"category": "CA", "text": "a2"},
        "B2": {"category": "CB", "text": "b2", "bans": ["%CC"]},
        "C1": {"category": "CC", "text": "c1", "bans": ["~P"]},
        "C2": {"category": "CC", "text": "c2", "bans": ["~A2"], "slot": "S"},
        "P": {"category": "CP", "text": "p, %CA, %CB", "bans": ["~C2"], "slot": "S"},
        "Q": {"category": "CQ", "text": "q\n%CA\n%CB, ~A"},
    }
    return b


CYCLE_TOKENS = ["~A", "~B", "%CA", "%CB", "%CC", "%CC?50", "%CA?100", "~P", "~Q", "~C1", "~C2", "%CP?60", "x"]


def test_ban_cycles_terminate_without_violation_couple_and_adetailer():
    b = cyclic_blocks()
    cycles = 0
    for seed in range(300):
        rr = random.Random(seed)
        prompt = ", ".join(rr.choice(CYCLE_TOKENS) for _ in range(rr.randint(2, 6)))
        if rr.random() < 0.4:
            prompt = prompt.replace(", x", "\nx")
        couple = {"separator": "\n", "background": rr.choice(["first", "last", None])} if rr.random() < 0.5 else None
        r, adds, plan = generate_like(prompt, b, seed, couple)
        again = generate_like(prompt, b, seed, couple)
        assert (again[0].text, again[1], plan_view(again[2])) == (r.text, adds, plan_view(plan))
        cycles += bool(r.ban_events) and any(t in prompt for t in ("~A", "%CA")) and any(
            t in prompt for t in ("~B", "%CB"))
        if r.structure is None or r.structure["kind"] != "regions":
            assert violations([u["block"] for u in r.uses], b) == [], (seed, prompt, r.text)
    assert cycles > 40  # the cyclic pair A <-> B really met in many prompts


@pytest.mark.parametrize("order", list(itertools.permutations(["~A", "~B", "~C"])))
def test_three_cycle_leftmost_wins_through_expansion(order):
    b = {"A": {"category": "X", "text": "a", "bans": ["~B"]}, "B": {"category": "Y", "text": "b", "bans": ["~C"]},
         "C": {"category": "Z", "text": "c", "bans": ["~A"]}}
    r = expansion.expand_positive(", ".join(order), b, 0)
    assert [u["block"] for u in r.uses] == [order[0][1:]]  # the winner kills its target and its attacker
    assert any(e.get("cycle") for e in r.ban_events)


def dag_blocks(r):
    """Random blocks with a ban DAG: a block only bans blocks of a HIGHER index, and %C only when every
    block of C has a higher index. Plain texts, no slots (Tier-2 order, O4, is order dependent on purpose)."""
    cats = ["CA", "CB", "CC", "CD"]
    names = [f"n{i}" for i in range(10)]
    blocks = {n: {"category": cats[r.randrange(4)], "text": n.upper(), "weight": r.randint(1, 3)} for n in names}
    for i, n in enumerate(names):
        bl = [f"~{names[j]}" for j in range(i + 1, 10) if r.random() < 0.2]
        for c in cats:
            if r.random() < 0.08 and all(int(m[1:]) > i for m, x in blocks.items() if x["category"] == c):
                bl.append("%" + c)
        if bl:
            blocks[n]["bans"] = bl
    return blocks


def test_order_independence_on_ban_dags():
    """54.2: grounded fixpoint, cycles are the ONLY place where the leftmost token decides. On a cycle-free
    ban graph the final set of used blocks does not depend on the order of the depth-0 tokens. Promised
    only where the keys stay the same: each category at most once (its occ counter keeps #0) and no
    block called twice (use_occ), no slots (Tier-2 slot conflicts are leftmost-wins by O4)."""
    checked = with_bans = 0
    for gseed in range(120):
        r = random.Random(gseed)
        blocks = dag_blocks(r)
        cats = sorted({x["category"] for x in blocks.values()})
        toks = [f"%{c}" + r.choice(["", "", "?60"]) for c in r.sample(cats, r.randint(1, len(cats)))]
        toks += [f"~{n}" for n in r.sample(sorted(blocks), r.randint(0, 3))]
        for seed in range(4):
            want = None
            orders = (list(itertools.permutations(toks)) if len(toks) <= 4
                      else [toks] + [r.sample(toks, len(toks)) for _ in range(7)])
            for order in orders:
                res = expansion.expand_positive(", ".join(order), blocks, seed)
                got = sorted(u["block"] for u in res.uses)
                with_bans += bool(res.ban_events)
                assert violations(got, blocks) == []
                if want is None:
                    want = got
                assert got == want, (gseed, seed, toks, order)
                checked += 1
    assert checked > 2000 and with_bans > 500  # bans really redraw / silence in many orders


# ---------------------------------------------------------------- c. determinism, independent scopes

NEG_A = "lowres, %PEmo, %POutfit?50"
NEG_B = "worst quality, %PChar, %PEmo, %PEmo, %PPose"


class FakeP:
    def __init__(self, prompt, negative, n=3):
        self.prompt = prompt
        self.negative_prompt = negative
        self.n_iter, self.batch_size, self.iteration = 1, n, 0
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [negative] * n
        self.all_hr_prompts = [prompt] * n
        self.all_hr_negative_prompts = [negative] * n


def run_generate(prompt, negative, seed, blocks):
    p = FakeP(prompt, negative)
    generate.process(p, "txt2img", (seed, True, False), lambda: json.loads(json.dumps(blocks)),
                     hook_ready=lambda: True, log=lambda *a: None)
    return p


def positive_view(p):
    return (p.all_prompts, p.all_hr_prompts, getattr(p, adetailer.P_ATTR),
            {k: v for k, v in p.extra_generation_params.items() if k != "PromptBlocks ADetailer"},
            state.last_picks["txt2img"])


def test_generate_is_deterministic_and_the_negative_never_moves_the_positive():
    b = fuzz_blocks()
    for seed in range(40):
        prompt = single_prompt(random.Random(seed * 13))
        p1 = run_generate(prompt, NEG_A, seed * 5, b)
        v1 = positive_view(p1)
        p2 = run_generate(prompt, NEG_A, seed * 5, b)
        assert positive_view(p2) == v1 and p2.all_negative_prompts == p1.all_negative_prompts
        p3 = run_generate(prompt, NEG_B, seed * 5, b)
        assert positive_view(p3) == v1, (seed, prompt)
        # The negative is its own scope: the positive prompt never moves the negative picks either.
        p4 = run_generate("other, %PChar, %PEmo", NEG_A, seed * 5, b)
        assert p4.all_negative_prompts == p1.all_negative_prompts
        assert p1.all_hr_prompts == p1.all_prompts and p1.all_hr_negative_prompts == p1.all_negative_prompts


def test_records_are_deterministic():
    b = fuzz_blocks()
    for seed in range(150):
        rr = random.Random(seed * 3)
        prompt, couple = couple_prompt(rr) if rr.random() < 0.5 else (single_prompt(rr), None)
        r1 = expansion.expand_positive(prompt, b, seed, couple=couple)
        r2 = expansion.expand_positive(prompt, copy.deepcopy(b), seed, couple=couple)
        assert r1 == r2


def test_adetailer_texts_never_move_the_positive_and_have_their_own_scope():
    b = fuzz_blocks()
    bare = copy.deepcopy(b)
    for blk in bare.values():
        blk.pop("adetailer", None)
    other_tab_differs = 0
    for seed in range(150):
        prompt = single_prompt(random.Random(seed * 17))
        r, adds, _ = generate_like(prompt, b, seed)
        r0 = expansion.expand_positive(prompt, bare, seed)
        assert (r0.text, r0.picks, r0.uses) == (r.text, r.picks, r.uses)
        # The same ADetailer text in another tab is another scope (ad/all/{block}/tab{t}).
        for name, text in adds[0]:
            raw = b[name]["adetailer"][0]
            forced = engine.first_uses(b, r.uses)
            bans = ban_rules.used_bans(b, r.uses)
            assert text == expansion.ad_text(raw, b, seed, block=name, tab=0, forced=forced, occupied=r.occupied,
                                             bans=bans)
            other = expansion.ad_text(raw, b, seed, block=name, tab=3, forced=forced, occupied=r.occupied,
                                      bans=bans)
            other_tab_differs += other != text
    assert other_tab_differs > 5


# ---------------------------------------------------------------- d. golden v2 vectors

# Expected strings were GENERATED FROM THE CURRENT CODE (engine v2, "PromptBlocks rng: 2", 2026-12-15) and
# checked by hand only for plausibility. They pin the key grammar through the public callers: if one of them
# changes, the rng: 2 contract changed (old images would no longer reproduce) -- never just regenerate them.
GOLDEN = [
    ("pos", "%PChar, %PEmo, %POutfit?30", 0, None, "bella, BELLA_DRESS, blush, smile"),
    ("pos", "%PPose, %PAcc?100, ~Bella*Look", 1, None, "cap, mole"),
    ("pos", "~Alice, %POutfit?100, %PEmo?50", 2, None, "alice, <lora:alice:1>, swimsuit, angry"),
    ("pos", "%PDuo, %POutfit", 3, {"separator": "\n", "background": "first"},
     "duo\nalice, ALICE_DRESS, cape, hat, frown\nalice, maid, <lora:alice:1>, <lora:maid:1>"),
    ("pos", "masterpiece\n%PChar, %PEmo\n%PChar", 4, {"separator": "\n", "background": "first"},
     "masterpiece\nbella, BELLA_DRESS, angry\nalice, ALICE_DRESS, <lora:alice:1>"),
    ("neg", "lowres, %PEmo, %PChar", 5, None, "lowres, angry, bella, BELLA_DRESS"),
    ("ad", "green eyes, %PEmo, ~Bella*Look", 6, None, "green eyes, smile, freckles"),
    ("pos", "%PChar, %POutfit?0, ~Hug", 7, None, "bella, BELLA_DRESS, hug, alice, ALICE_DRESS, <lora:alice:1>"),
]


def golden_value(kind, prompt, seed, couple):
    b = fuzz_blocks()
    if kind == "neg":
        return expansion.expand_negative(prompt, b, seed)[0]
    if kind == "ad":
        return expansion.ad_text(prompt, b, seed, block="Bella", tab=0, forced=None, occupied=None, bans=None)
    return expansion.expand_positive(prompt, b, seed, couple=couple).text


@pytest.mark.parametrize("kind,prompt,seed,couple,want", GOLDEN)
def test_golden_v2_vectors(kind, prompt, seed, couple, want):
    assert golden_value(kind, prompt, seed, couple) == want
