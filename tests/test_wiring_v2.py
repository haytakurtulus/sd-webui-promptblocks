"""Design notes 54.11 step 3b: the single-scope runtime paths (no Couple regions) run on engine v2 through
pb_core/expansion.py: generate (positive / hires / negative), ADetailer texts, preview, Pin, the save-time /
health checks, and the "PromptBlocks rng: 2" infotext key. Step 3c: the Couple path too (tests retargeted
here; the new Couple-lines tests are in tests/test_couple_v2.py)."""
import copy
import json
import pathlib

import pytest

from pb_core import (ad_regions, adetailer, bans, couple, create, engine, expansion, formsave, generate, health,
                     parser, picks, preview, rng, state, storage, subrows)

BLOCKS = {
    "Alice": {"category": "PChar", "text": "1girl, alice", "lora": "<lora:alice:0.8>",
              "adetailer": ["blue eyes, %PEmo", "", "alice hands", ""],
              "subs": [{"name": "armor", "text": "armor", "mode": "include", "slot": "Outfit"},
                       {"name": "cape", "text": "cape", "mode": "random", "slot": None}]},
    "Bella": {"category": "PChar", "text": "1girl, bella", "adetailer": ["green eyes, %PEmo", "", "", ""],
              "subs": [{"name": "dress", "text": "red dress", "mode": "include", "slot": "Outfit"}]},
    "Ninja": {"category": "PChar", "text": "ninja, mask", "bans": ["%PEmo"],
              "adetailer": ["mask face", "", "", ""]},
    "Maid": {"category": "POutfit", "text": "maid dress", "slot": "Outfit"},
    "Suit": {"category": "POutfit", "text": "suit", "slot": "Outfit"},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
    "calm": {"category": "PEmo", "text": "calm"},
    "Forest": {"category": "PBg", "text": "forest"},
    "Beach": {"category": "PBg", "text": "beach"},
    "lowq": {"category": "PNeg", "text": "lowres"},
    "badh": {"category": "PNeg", "text": "bad hands"},
}
PROMPTS = [
    "masterpiece, %PChar, %PEmo, %PBg",
    "%POutfit, ~Alice, %PEmo",
    "~Alice.armor, %PChar, %PBg?50",
    "%PChar, ~Ninja, %PEmo, %PBg",
    "line one, %PChar\nline two, %PEmo",
]
NEGATIVE = "%PNeg, worst quality"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


def load(blocks=BLOCKS):
    return lambda: json.loads(json.dumps(blocks))


class FakeP:
    def __init__(self, prompt, negative=NEGATIVE, n=1, hires=True):
        self.prompt = prompt
        self.negative_prompt = negative
        self.n_iter, self.batch_size, self.iteration = 1, n, 0
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [negative] * n
        if hires:
            self.all_hr_prompts = [prompt] * n
            self.all_hr_negative_prompts = [negative] * n


def generate_run(prompt, seed, blocks=BLOCKS, n=1, add_adetailer=True, **kw):
    p = FakeP(prompt, n=n, **kw)
    generate.process(p, "txt2img", (seed, add_adetailer, False), load(blocks), hook_ready=lambda: True,
                     log=lambda *a: None)
    return p


# ---------------------------------------------------------------- generate vs preview (single scope)

@pytest.mark.parametrize("prompt", PROMPTS)
@pytest.mark.parametrize("seed", [0, 3, 17, 4242])
def test_generate_and_preview_agree(prompt, seed, monkeypatch):
    recorded = []
    original = adetailer.all_additions

    def spy(blocks, uses, seeds, errors=None, occupied=None, **kw):
        recorded.append(occupied)
        return original(blocks, uses, seeds, errors, occupied=occupied, **kw)

    monkeypatch.setattr(adetailer, "all_additions", spy)
    p = generate_run(prompt, seed)
    body = preview.preview_response(prompt, seed, load=load())
    r = picks.expand_one(prompt, BLOCKS, seed)
    # Same text and the same records.
    assert body["text"] == p.all_prompts[0] == p.all_hr_prompts[0] == r.text
    assert state.last_picks["txt2img"] == r.picks
    summary = picks.summary(r.picks, r.trace)
    info = p.extra_generation_params.get(generate.PICKS_INFOTEXT_KEY)
    assert (info.value_at(0) if info is not None else "") == summary
    assert body["subs_picked"] == subrows.api_trace(r.trace)
    # The same occupied map: the preview's line and what Generate handed to the ADetailer texts.
    assert body["occupied_slots"] == sorted(s for s, who in recorded[0][0].items() if who)
    # The same ADetailer additions.
    table = getattr(p, adetailer.P_ATTR)
    want = adetailer.preview_entries(table[0]) if table else []
    assert body["adetailer"]["tabs"] == want


def test_generate_and_preview_agree_with_couple_on_but_no_separator(monkeypatch):
    # Couple Basic on, prompt without its separator and too few lines for Couple: both give the one-scope
    # result (engine.expand_lines kind "single" == expansion.expand_positive).
    payload = {"enable": True, "compatibility": True, "mode": "Basic", "separator": "COUPLE",
               "direction": "Horizontal", "background": "First Line"}
    reading = couple.parse_args(preview.couple_args(payload))
    assert reading.settings is not None
    monkeypatch.setattr(couple, "read", lambda p: reading)
    prompt = "masterpiece, %PChar, %PEmo\nsecond line %PBg"
    for seed in range(10):
        p = FakeP(prompt)
        generate.process(p, "txt2img", (seed, True, False), load(), hook_ready=lambda: False,
                         log=lambda *a: None, couple_enabled=True)
        body = preview.preview_response(prompt, seed, load=load(), couple_payload=payload, couple_enabled=True)
        assert "regions" not in body
        assert body["text"] == p.all_prompts[0] == expansion.expand_positive(prompt, BLOCKS, seed).text


def test_couple_path_is_engine_v2_lines_in_both(monkeypatch):
    # Step 3c (replaces the old-regions-path test): with the separator in the prompt both use engine v2
    # lines (expansion.expand_positive(couple=...)); picks.uses_old_regions is gone.
    assert not hasattr(picks, "uses_old_regions")
    payload = {"enable": True, "compatibility": True, "mode": "Basic", "separator": "",
               "direction": "Horizontal", "background": "First Line"}
    reading = couple.parse_args(preview.couple_args(payload))
    monkeypatch.setattr(couple, "read", lambda p: reading)
    prompt = "masterpiece\n%PChar, %PEmo\n~Bella"
    regs = picks.regions_of(reading.settings)
    for seed in range(5):
        p = FakeP(prompt)
        generate.process(p, "txt2img", (seed, True, False), load(), hook_ready=lambda: False,
                         log=lambda *a: None, couple_enabled=True)
        body = preview.preview_response(prompt, seed, load=load(), couple_payload=payload, couple_enabled=True)
        want = expansion.expand_positive(prompt, BLOCKS, seed, couple=regs)
        assert want.structure["kind"] == "regions"
        assert body["text"] == p.all_prompts[0] == p.all_hr_prompts[0] == want.text
        assert "regions" in body


# ---------------------------------------------------------------- domains / scopes

def test_positive_and_negative_are_independent():
    # P1: the same category in the positive and the negative prompt must not pair up (own scopes).
    blocks = dict(BLOCKS, a1={"category": "X", "text": "x1"}, a2={"category": "X", "text": "x2"})
    pairs = {}
    for seed in range(400):
        pos = expansion.expand_positive("%X", blocks, seed).text
        neg, _ = expansion.expand_negative("%X", blocks, seed)
        pairs[(pos, neg)] = pairs.get((pos, neg), 0) + 1
    assert set(pairs) == {(a, b) for a in ("x1", "x2") for b in ("x1", "x2")}
    assert min(pairs.values()) > 60


def test_generate_lists_use_their_scopes():
    p = generate_run("%PChar, %PEmo", 41, n=3)
    seeds = [41, 42, 43]
    assert p.all_prompts == p.all_hr_prompts == [expansion.expand_positive("%PChar, %PEmo", BLOCKS, s).text
                                                 for s in seeds]
    assert p.all_negative_prompts == p.all_hr_negative_prompts == [
        expansion.expand_negative(NEGATIVE, BLOCKS, s)[0] for s in seeds]
    # A custom hires prompt uses the positive scope too: the same tokens give the same picks.
    p = FakeP("%PChar, %PEmo")
    p.all_hr_prompts = ["highres, %PChar, %PEmo"]
    generate.process(p, "txt2img", (5, False, False), load(), hook_ready=lambda: False, log=lambda *a: None)
    assert p.all_hr_prompts == ["highres, " + p.all_prompts[0]]


def test_adetailer_text_is_independent_of_the_positive():
    # P1: "%PEmo" in the main prompt and in Bella's ADetailer text... forced (same pick); in a text of a
    # block whose prompt does not use PEmo, the ADetailer draw is independent of the positive's draws.
    blocks = copy.deepcopy(BLOCKS)
    blocks["Bella"]["adetailer"] = ["%PBg", "", "", ""]
    pairs = set()
    for seed in range(200):
        r = picks.expand_one("~Bella, %PEmo, %POutfit", blocks, seed)
        ad = adetailer.image_additions(blocks, r.uses, seed, occupied=r.occupied)[0]
        pairs.add((r.picks[0]["block"], dict(ad)["Bella"]))
    assert len(pairs) == 6


# ---------------------------------------------------------------- ADetailer forced / occupied

def test_adetailer_forced_is_the_first_use_in_text_order_including_block_calls():
    # P7 / O6: after Pin ("%PEmo" -> "~happy") the ADetailer %PEmo still gets happy.
    for seed in range(30):
        r = picks.expand_one("~Alice, ~happy", BLOCKS, seed)
        ad = dict(adetailer.image_additions(BLOCKS, r.uses, seed, occupied=r.occupied)[0])
        assert ad["Alice"] == "blue eyes, smile"
    # First use in text order wins, whatever produced it.
    r = picks.expand_one("~sad, %PEmo", BLOCKS, 0)
    assert engine.first_uses(BLOCKS, r.uses)["PEmo"] == "sad"


def test_pin_keeps_adetailer_picks():
    prompt = "~Alice, %PEmo, %PBg"
    for seed in range(40):
        r = picks.expand_one(prompt, BLOCKS, seed)
        pinned, _ = picks.pin_prompt(prompt, r.picks, BLOCKS)
        r2 = picks.expand_one(pinned, BLOCKS, seed)
        assert r2.text == r.text
        assert (adetailer.image_additions(BLOCKS, r.uses, seed, occupied=r.occupied)
                == adetailer.image_additions(BLOCKS, r2.uses, seed, occupied=r2.occupied))


def test_adetailer_texts_inherit_the_occupied_map():
    # The main prompt's ~Alice.armor occupies Outfit; Bella's dress (slotted sub) in the ADetailer text is
    # left out, as it would be in the main prompt.
    blocks = copy.deepcopy(BLOCKS)
    blocks["Alice"]["adetailer"] = ["~Bella", "", "", ""]
    r = picks.expand_one("~Alice.armor", blocks, 0)
    assert "Outfit" in r.occupied
    got = dict(adetailer.image_additions(blocks, r.uses, 0, occupied=r.occupied)[0])
    assert got["Alice"] == "1girl, bella"
    free = dict(adetailer.image_additions(blocks, r.uses, 0)[0])
    assert free["Alice"] == "1girl, bella, red dress"


def test_adetailer_scope_per_block_and_tab():
    blocks = {"a": {"category": "A", "text": "a", "adetailer": ["%X", "%X", "", ""]},
              "b": {"category": "B", "text": "b", "adetailer": ["%X", "", "", ""]},
              **{f"x{i}": {"category": "X", "text": f"x{i}"} for i in range(8)}}
    differ_tab = differ_block = 0
    for seed in range(100):
        r = picks.expand_one("~a, ~b", blocks, seed)
        adds = adetailer.image_additions(blocks, r.uses, seed, occupied=r.occupied)
        a1, b1 = (t for _, t in adds[0])
        a2 = adds[1][0][1]
        for k, (name, text) in ((0, ("a", a1)), (1, ("a", a2)), (0, ("b", b1))):
            assert text == expansion.ad_text("%X", blocks, seed, block=name, tab=k, forced={"A": "a", "B": "b"},
                                             occupied=r.occupied, bans={})
        differ_tab += a1 != a2
        differ_block += a1 != b1
    assert differ_tab > 60 and differ_block > 60


def test_region_additions_scope_and_forced():
    blocks = copy.deepcopy(BLOCKS)
    prompt = "bg, %PEmo\n~Alice\n~Bella, ~sad"
    for seed in range(20):
        r = picks.expand_one(prompt, blocks, seed, {"separator": "\n", "background": "first"})
        plan = ad_regions.image_plan(blocks, r.structure, r.text, seed)
        alice, bella = plan.additions[0]
        common_emo = next(u["block"] for u in r.uses if u.get("region") is None and u["block"] in
                          ("happy", "sad", "calm"))
        assert alice == [("Alice", "blue eyes, " + blocks[common_emo]["text"])]
        # Bella's own line uses ~sad (a block call): first use of her line wins over the common line.
        assert bella == [("Bella", "green eyes, tears")]
        assert r.structure["lines"][2]["forced"]["PEmo"] == "sad"
        # Each region text in its own scope ad/r{k}/... with the line's forced / occupied / bans.
        bg, line = r.structure["lines"][0], r.structure["lines"][1]
        assert alice[0][1] == expansion.ad_text(blocks["Alice"]["adetailer"][0], blocks, seed, block="Alice",
                                                tab=0, region=0, forced=line["forced"],
                                                occupied=line["occupied"],
                                                bans=bans.used_bans(blocks, bg["uses"] + line["uses"]))


# ---------------------------------------------------------------- Pin (R6)

BANNED = {"kind": "category", "category": "PEmo", "block": None, "silenced": True}
WON = {"kind": "category", "category": "PChar", "block": "Alice"}


@pytest.mark.parametrize("prompt,want", [
    ("a, %PEmo, b", "a, b"),
    ("%PEmo, b", "b"),
    ("a, %PEmo", "a"),
    ("a, %PEmo\nb, c", "a\nb, c"),
    ("a\n%PEmo, b\nc", "a\nb\nc"),
    ("a\n%PEmo\nc", "a\n\nc"),          # a line left empty stays: the line structure is kept
    ("a, %PEmo COUPLE b", "a, COUPLE b"),  # a Couple separator word is never removed
    ("a, (%PEmo:1.2), b", "a, b"),
    ("a, %PEmo?40, b", "a, b"),
    ("x %PEmo y", "x y"),
])
def test_pin_removes_a_ban_silenced_category_token_with_its_own_comma(prompt, want):
    assert picks.pin_prompt(prompt, [BANNED], BLOCKS) == (want, 1)


def test_pin_silenced_and_won_tokens_together():
    assert picks.pin_prompt("%PChar, %PEmo, %PEmo, z", [WON, BANNED, BANNED], BLOCKS) == ("~Alice, z", 3)
    assert picks.pin_prompt("x, %PEmo, %PEmo", [BANNED, BANNED], BLOCKS) == ("x", 2)


def test_pin_of_a_real_silenced_pick_keeps_the_text():
    prompt = "%PChar, %PEmo\n%PBg, best"
    found = 0
    for seed in range(200):
        r = picks.expand_one(prompt, BLOCKS, seed)
        pinned, n = picks.pin_prompt(prompt, r.picks, BLOCKS)
        assert pinned.count("\n") == 1
        assert picks.expand_one(pinned, BLOCKS, seed).text == r.text
        if any(p.get("silenced") for p in r.picks):
            found += 1
            assert "%PEmo" not in pinned and n == 3
    assert found > 20


# ---------------------------------------------------------------- infotext

def test_rng_infotext_written_with_the_seed():
    p = generate_run("%PChar", 5)
    assert p.extra_generation_params[generate.RNG_INFOTEXT_KEY] == "2"
    assert generate.RNG_INFOTEXT_KEY == "PromptBlocks rng"
    assert generate.SEED_INFOTEXT_KEY in p.extra_generation_params


def test_no_rng_infotext_when_nothing_expanded():
    p = FakeP("plain", negative="lowres")
    p.extra_generation_params[generate.RNG_INFOTEXT_KEY] = "2"  # a previous run on the same p
    generate.process(p, "txt2img", (5, True, False), load(), hook_ready=lambda: False, log=lambda *a: None)
    assert generate.RNG_INFOTEXT_KEY not in p.extra_generation_params
    assert generate.SEED_INFOTEXT_KEY not in p.extra_generation_params


def test_rng_infotext_also_with_couple_regions(monkeypatch):
    # Step 3c (replaces the step 3b exception for the old regions path): "PromptBlocks rng: 2" is written
    # whenever the seed key is, Couple regions included.
    payload = {"enable": True, "compatibility": True, "mode": "Basic", "separator": "",
               "direction": "Horizontal", "background": "First Line"}
    reading = couple.parse_args(preview.couple_args(payload))
    monkeypatch.setattr(couple, "read", lambda p: reading)

    def run(prompt, hr=None):
        p = FakeP(prompt)
        p.extra_generation_params[generate.RNG_INFOTEXT_KEY] = "2"  # a previous run on the same p
        if hr is not None:
            p.all_hr_prompts = [hr]
        generate.process(p, "txt2img", (5, False, False), load(), hook_ready=lambda: False,
                         log=lambda *a: None, couple_enabled=True)
        return p.extra_generation_params

    params = run("bg\n%PChar\n~Bella")
    assert generate.SEED_INFOTEXT_KEY in params and params[generate.RNG_INFOTEXT_KEY] == "2"
    assert generate.REGIONS_INFOTEXT_KEY in params
    assert run("bg, %PChar, ~Bella")[generate.RNG_INFOTEXT_KEY] == "2"
    assert run("bg, %PChar, ~Bella", hr="bg\n%PChar\n~Bella")[generate.RNG_INFOTEXT_KEY] == "2"


# ---------------------------------------------------------------- save-time / health checks

def test_checks_use_expansion_check(monkeypatch):
    calls = []
    original = expansion.check

    def spy(text, blocks, **kw):
        calls.append((text, kw))
        return original(text, blocks, **kw)

    monkeypatch.setattr(expansion, "check", spy)
    new, err = create.build_new_block(BLOCKS, "Newb", "PNew", "%PChar, ~Alice")
    assert err is None and calls == [("~Newb", {})]
    calls.clear()
    blocks = dict(BLOCKS, loop={"category": "L", "text": "~loop"})
    assert formsave.cycle_error(blocks, "Alice") is None
    assert all(kw.get("seed", 0) == 0 for _, kw in calls) and calls
    assert "nests" in formsave.cycle_error(blocks, "loop") or "deep" in formsave.cycle_error(blocks, "loop")


def test_health_stops_early_without_a_seed_dependent_decision(monkeypatch):
    seeds = []
    original = expansion.check

    def spy(text, blocks, **kw):
        seeds.append((text, kw.get("seed")))
        return original(text, blocks, **kw)

    monkeypatch.setattr(expansion, "check", spy)
    fixed = {"a": {"category": "A", "text": "plain ~b"}, "b": {"category": "B", "text": "b"}}
    assert health._cycle_finding("a", fixed["a"], fixed) is None
    assert seeds == [("~a", 0)]
    seeds.clear()
    rand = {"a": {"category": "A", "text": "%B"}, "b1": {"category": "B", "text": "b"},
            "b2": {"category": "B", "text": "c"}}
    assert health._cycle_finding("a", rand["a"], rand) is None
    assert [s for _, s in seeds] == list(health.CYCLE_SEEDS)


def test_health_finds_a_cycle_reachable_only_with_some_picks():
    blocks = {"start": {"category": "S", "text": "%Pick"},
              **{f"ok{i}": {"category": "Pick", "text": f"fine {i}"} for i in range(5)},
              "bad": {"category": "Pick", "text": "~bad"}}
    seed0 = expansion.check("~start", blocks)  # the save-time check (seed 0) may pass
    finding = health._cycle_finding("start", blocks["start"], blocks)
    assert finding is not None and finding["kind"] == "cycle"
    assert seed0 is not None


# ---------------------------------------------------------------- no random stream left

@pytest.mark.parametrize("module", ["generate", "adetailer", "ad_regions", "preview", "create", "formsave",
                                    "health", "picks"])
def test_no_random_stream_in_wired_modules(module):
    # Step 3c: picks.py has no random stream left either (the old Couple-regions path is gone).
    src = (pathlib.Path(parser.__file__).parent / f"{module}.py").read_text(encoding="utf-8")
    assert "random.Random(" not in src
    assert "parser.expand(" not in src
    assert "expand_regions(" not in src


def test_rng_key_of_a_plain_pick_matches_the_grammar():
    # Golden v2 vector style check: a lone %PEmo at depth 0 picks the head of its keyed rank list.
    for seed in range(20):
        want = rng.rank_weighted(seed, rng.key("pos", "main", "pick", "PEmo#0"),
                                 [(n, 1) for n in ("calm", "happy", "sad")])[0]
        assert picks.expand_one("%PEmo", BLOCKS, seed).picks[0]["block"] == want
