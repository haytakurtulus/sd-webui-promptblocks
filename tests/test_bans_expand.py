"""Block bans at Generate / Preview (design notes section 38, steps 2 and 3; the redraw rules are in
test_bans_redraw.py): pool filtering, silencing, negative prompts, reporting. Engine v2 (design notes 54) since
step 3d; the v1 fast-path parity proofs against legacy_parser_v1 were removed with the v1 engine."""

import copy

import pytest

from pb_core import adetailer, bans, engine, generate, parser, picks, state


# ---------------------------------------------------------------- acceptance 2: pool filtering

BLOCKS = {
    "ninja": {"category": "PCharacter", "text": "ninja, mask", "bans": ["~happy"]},
    "saber": {"category": "PCharacter", "text": "1girl, saber"},
    "happy": {"category": "PEmotion", "text": "smile", "lora": "<lora:happy:0.5>",
              "adetailer": ["happy face", "", "", ""],
              "subs": [{"name": "big", "text": "grin", "mode": "include", "slot": None},
                       {"name": "lips", "text": "open mouth", "mode": "include", "slot": "mouth"}]},
    "sad": {"category": "PEmotion", "text": "tears"},
    "angry": {"category": "PEmotion", "text": "frown"},
    "run": {"category": "PPose", "text": "running, %PEmotion, ~smile"},
    "smile": {"category": "PFace", "text": "big smile"},
}


def with_bans(**changes):
    blocks = copy.deepcopy(BLOCKS)
    for name, value in changes.items():
        blocks[name]["bans"] = value
    return blocks


def expand(prompt, blocks, seed, **kw):
    return engine.expand(prompt, blocks, seed, **kw)


def test_banned_block_is_kept_out_of_the_pool():
    # Engine v2: the line is reported only when the ban changed the pick (happy ranked first).
    seen = set()
    ninja_seen = reported = 0
    for seed in range(300):
        pk, ev = [], []
        out = expand("%PCharacter, %PEmotion", BLOCKS, seed, picks=pk, ban_events=ev)
        if pk[0]["block"] == "ninja":
            ninja_seen += 1
            assert pk[1]["block"] in ("sad", "angry")
            seen.add(pk[1]["block"])
            assert "smile" not in out and out.startswith("ninja, mask, ")
            assert bans.ban_lines(ev) in ([], ["⛔ ninja: ~happy kept out of %PEmotion"])
            reported += bool(ev)
        else:
            assert ev == []
    assert reported > 10
    assert ninja_seen > 50 and seen == {"sad", "angry"}


def test_pool_filter_keeps_the_weights_of_the_rest():
    blocks = copy.deepcopy(BLOCKS)
    blocks["sad"]["weight"] = 3
    counts = {"angry": 0, "sad": 0}
    for seed in range(3000):
        pk = []
        expand("%PCharacter, %PEmotion", blocks, seed, picks=pk)
        if pk[0]["block"] == "ninja":
            counts[pk[1]["block"]] += 1  # never "happy" (KeyError otherwise)
    share = counts["sad"] / sum(counts.values())
    assert 0.68 <= share <= 0.82  # weights 3 : 1 of the rest


def test_banned_category_silences_the_token_with_clean_commas():
    blocks = with_bans(ninja=["%PEmotion"])
    for seed in range(100):
        pk, ev = [], []
        out = expand("%PCharacter, %PEmotion", blocks, seed, picks=pk, ban_events=ev)
        if pk[0]["block"] == "ninja":
            assert out == "ninja, mask"
            assert pk[1] == {"kind": "category", "category": "PEmotion", "block": None, "silenced": True}
            assert bans.ban_lines(ev) == ["⛔ ninja: %PEmotion silenced"]
    for prompt, want in (("a, %PEmotion, b, ~ninja", "a, b, ninja, mask"),
                         ("%PEmotion, a, ~ninja", "a, ninja, mask"),
                         ("~ninja,%PEmotion", "ninja, mask"),
                         ("~ninja, %PEmotion,\n%PEmotion, x", "ninja, mask, x")):
        assert expand(prompt, blocks, 0) == want


def test_every_pool_block_banned_silences_the_token():
    blocks = with_bans(ninja=["~happy", "~sad", "~angry"])
    ev = []
    assert expand("~ninja, %PEmotion", blocks, 3, ban_events=ev) == "ninja, mask"
    assert bans.ban_lines(ev) == ["⛔ ninja: %PEmotion silenced (every block of it is banned)"]


# ---------------------------------------------------------------- acceptance 3: selection pass first

def test_pose_text_is_expanded_after_the_selection_pass():
    blocks = with_bans(ninja=["%PEmotion", "~smile"])
    ninja_seen = 0
    for seed in range(200):
        pk, ev = [], []
        out = expand("%PPose, %PCharacter, %PEmotion", blocks, seed, picks=pk, ban_events=ev)
        if pk[1]["block"] == "ninja":
            ninja_seen += 1
            assert out == "running, ninja, mask"
            assert bans.ban_lines(ev) == ["⛔ ninja: %PEmotion silenced", "⛔ ninja: ~smile silenced"]
        else:
            assert "big smile" in out
    assert ninja_seen > 50


def test_nested_pool_is_filtered_by_a_pick_further_right():
    for seed in range(200):
        pk = []
        out = expand("%PPose, %PCharacter", BLOCKS, seed, picks=pk)
        if pk[1]["block"] == "ninja":
            assert "grin" not in out and out.split(", ")[1] in ("tears", "frown")


# ---------------------------------------------------------------- acceptance 4: direct calls

def test_banned_direct_calls_are_silenced_left_and_right():
    for prompt in ("~happy, ~ninja", "~ninja, ~happy", "~happy.big, ~ninja", "~ninja, ~happy*mouth"):
        ev = []
        assert expand(prompt, BLOCKS, 0, ban_events=ev) == "ninja, mask"
        token = prompt.replace("~ninja", "").strip(", ")
        assert bans.ban_lines(ev) == [f"⛔ ninja: {token} silenced"]


def test_banned_direct_call_inside_another_block_is_silenced():
    blocks = copy.deepcopy(BLOCKS)
    blocks["scene"] = {"category": "PScene", "text": "park, ~happy, day"}
    assert expand("~ninja, ~scene", blocks, 0) == "ninja, mask, park, day"
    assert expand("~scene, ~ninja", blocks, 0) == "park, day, ninja, mask"
    # Bans of a block met deeper apply to what is expanded after it (left to right).
    blocks["cast"] = {"category": "PScene", "text": "~ninja"}
    assert expand("~cast, ~happy", blocks, 0) == "ninja, mask"


def test_direct_calls_of_a_banned_category_are_silenced():
    blocks = with_bans(ninja=["%PEmotion"])
    assert expand("~ninja, ~sad, ~happy.big, x", blocks, 0) == "ninja, mask, x"


def test_the_banner_is_never_silenced_by_its_own_bans():
    blocks = with_bans(ninja=["%PCharacter", "~ninja"])
    assert expand("~ninja, ~ninja", blocks, 0) == "ninja, mask, ninja, mask"
    assert expand("~ninja, ~saber", blocks, 0) == "ninja, mask"
    # A %PCharacter token is a call of the banned category; engine v2 (design notes 54): its only candidate
    # left is the banner itself, which its own bans never cover, so it resolves to ninja (v1: silenced).
    for seed in range(20):
        assert expand("%PCharacter, ~ninja", blocks, seed) == "ninja, mask, ninja, mask"
    # Picked by its own category before any ban is active, the banner itself stays.
    blocks = with_bans(ninja=["%PCharacter"])
    for seed in range(50):
        pk = []
        out = expand("%PCharacter, ~saber", blocks, seed, picks=pk)
        if pk[0]["block"] == "ninja":
            assert out == "ninja, mask"
        else:
            assert out == "1girl, saber, 1girl, saber"


def test_mutual_explicit_bans_left_one_wins():
    blocks = copy.deepcopy(BLOCKS)
    blocks["happy"]["bans"] = ["~ninja"]
    assert expand("~ninja, ~happy", blocks, 0) == "ninja, mask"
    assert expand("~happy, ~ninja", blocks, 0) == "smile, grin, open mouth, <lora:happy:0.5>"


def test_earlier_pick_banned_by_a_later_pick_is_redrawn():
    # Step 3 replaced the step-2 interim rule (silence): happy, banned by ninja further right, is
    # redrawn from the rest of %PEmotion. Engine v2: the redraw is the next entry of the same keyed rank,
    # so it is the pick the same seed gives when happy is not in the pool at all.
    no_happy = {n: b for n, b in BLOCKS.items() if n != "happy"}
    hit = 0
    for seed in range(300):
        plain = []
        expand("%PEmotion, %PCharacter", {n: {k: v for k, v in b.items() if k != "bans"}
                                          for n, b in BLOCKS.items()}, seed, picks=plain)
        first, second = plain[0]["block"], plain[1]["block"]
        pk, ev, tr = [], [], []
        out = expand("%PEmotion, %PCharacter", BLOCKS, seed, picks=pk, ban_events=ev, trace=tr)
        if first == "happy" and second == "ninja":
            hit += 1
            alt = []
            expand("%PEmotion", no_happy, seed, picks=alt)
            want = alt[0]["block"]
            assert [p["block"] for p in pk] == [want, "ninja"]
            assert out == BLOCKS[want]["text"] + ", ninja, mask"
            # Engine v2 reports a redraw as "kept out" (the rank moved past it; no "redrawn" events).
            assert bans.ban_lines(ev) == ["⛔ ninja: ~happy kept out of %PEmotion"]
            assert picks.summary(pk, tr) == f"PEmotion={want}, PCharacter=ninja"
            assert picks.pin_prompt("%PEmotion, %PCharacter", pk, BLOCKS) == (f"~{want}, ~ninja", 2)
        else:
            assert [p["block"] for p in pk] == [first, second] and ev == []
    assert hit > 10


def test_silenced_slot_draw_is_recorded_as_silenced():
    pk = []
    expand("~ninja, ~happy*mouth", BLOCKS, 0, picks=pk)
    assert pk == [{"kind": "slot", "name": "happy", "slot": "mouth", "sub": None, "silenced": True}]
    assert picks.summary(pk, []) == ""


def test_whole_text_silenced_cleans_the_parent_separator():
    blocks = with_bans(ninja=["%PEmotion"])
    blocks["mood"] = {"category": "PMood", "text": "%PEmotion"}
    assert expand("a, ~mood, b, ~ninja", blocks, 0) == "a, b, ninja, mask"


@pytest.mark.parametrize("prompt, want", [
    ("~ninja, (%PEmotion:1.2), detailed", "ninja, mask, detailed"),
    ("~ninja, ( %PEmotion ), detailed", "ninja, mask, detailed"),
    ("~ninja, [%PEmotion], detailed", "ninja, mask, detailed"),
    ("~ninja, [%PEmotion:0.5], detailed", "ninja, mask, detailed"),
    ("~ninja, ((%PEmotion)), detailed", "ninja, mask, detailed"),
    ("~ninja, ([ %PEmotion , ~sad ]:1.1), detailed", "ninja, mask, detailed"),
    ("(%PEmotion:1.2), ~ninja", "ninja, mask"),
    ("~ninja, (%PEmotion, red:1.2), x", "ninja, mask, (red:1.2), x"),
    ("~ninja, ((%PEmotion), red), x", "ninja, mask, (red), x"),
    ("~ninja, (%PEmotion:1.2)", "ninja, mask"),
])
def test_silenced_token_removes_its_emptied_attention_group(prompt, want):
    blocks = with_bans(ninja=["%PEmotion"])
    assert expand(prompt, blocks, 0) == want


def test_emptied_group_across_levels_and_user_written_empty_groups_stay():
    blocks = with_bans(ninja=["%PEmotion"])
    blocks["pose"] = {"category": "PPose", "text": "standing"}
    blocks["mood"] = {"category": "PMood", "text": "(%PEmotion:1.3)"}
    blocks["mood2"] = {"category": "PMood", "text": "%PEmotion"}
    assert expand("~pose, ~ninja, (%PEmotion:1.2), detailed", blocks, 0) == "standing, ninja, mask, detailed"
    assert expand("~ninja, ~mood, x", blocks, 0) == "ninja, mask, x"
    assert expand("~ninja, (~mood2:1.2), x", blocks, 0) == "ninja, mask, x"
    # Empty groups the user wrote are kept exactly, on the ban path and on the fast path.
    assert expand("~ninja, (:1.2), ( ), [], [:0.5], %PEmotion, x", blocks, 0) == \
        "ninja, mask, (:1.2), ( ), [], [:0.5], x"
    plain = copy.deepcopy(BLOCKS)
    plain["ninja"].pop("bans")
    assert expand("~ninja, (:1.2), ( ), [], [:0.5]", plain, 0) == "ninja, mask, (:1.2), ( ), [], [:0.5]"


# ---------------------------------------------------------------- acceptance 5: no LoRA / uses / ADetailer

def test_silenced_block_adds_no_lora_no_use_no_adetailer_text():
    uses = []
    out = expand("~ninja, ~happy, %PEmotion", BLOCKS, 1, uses=uses)
    assert "<lora:happy" not in out
    assert "happy" not in [u["block"] for u in uses]
    assert adetailer.image_additions(BLOCKS, uses, 1) == [[], [], [], []]
    # Without the banner, happy is used with LoRA and ADetailer text.
    uses = []
    out = expand("~happy", BLOCKS, 1, uses=uses)
    assert "<lora:happy:0.5>" in out
    assert adetailer.image_additions(BLOCKS, uses, 1)[0] == [("happy", "happy face")]


def test_silenced_block_adds_no_bans_of_its_own():
    blocks = copy.deepcopy(BLOCKS)
    blocks["happy"]["bans"] = ["~sad"]
    # happy is silenced by ninja, so its ban on sad does not apply.
    assert expand("~ninja, ~happy, ~sad", blocks, 0) == "ninja, mask, tears"


# ---------------------------------------------------------------- negative prompts, generate, reporting

@pytest.fixture
def isolated_state(monkeypatch):
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


class FakeP:
    def __init__(self, prompt, negative, n=2):
        self.prompt = prompt
        self.negative_prompt = negative
        self.n_iter, self.batch_size, self.iteration = 1, n, 0
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [negative] * n


def test_negative_prompt_has_its_own_ban_set(isolated_state):
    lines = []
    p = FakeP("~ninja, %PEmotion", "~happy, worst quality")
    generate.process(p, "txt2img", (5, False), lambda: BLOCKS, hook_ready=lambda: False,
                     log=lambda *a: None, debug=lambda *a: lines.append(" ".join(map(str, a))))
    assert p.all_negative_prompts == ["smile, grin, open mouth, worst quality"] * 2
    assert all("smile" not in pr for pr in p.all_prompts)
    p = FakeP("x", "~ninja, ~happy")
    generate.process(p, "txt2img", (5, False), lambda: BLOCKS, hook_ready=lambda: False, log=lambda *a: None)
    assert p.all_negative_prompts == ["ninja, mask"] * 2


def test_generate_console_line_and_final_picks(isolated_state):
    lines = []
    p = FakeP("%PCharacter, %PEmotion", "~ninja, ~sad")
    blocks = with_bans(ninja=["%PEmotion"])
    # Section 54 step 3b: Generate uses engine v2 (picks.expand_one), so the seed is searched with it.
    seed = next(s for s in range(100) if picks.expand_one("%PCharacter", blocks, s).text.startswith("ninja"))
    generate.process(p, "txt2img", (seed, False), lambda: blocks, hook_ready=lambda: False,
                     log=lambda *a: None, debug=lambda *a: lines.append(" ".join(map(str, a))))
    ban_lines = [ln for ln in lines if ln.startswith("bans image")]
    assert ban_lines[0] == ("bans image 0: ninja: %PEmotion silenced | negative: ninja: ~sad silenced")
    assert all(ln.isascii() for ln in ban_lines)
    value = p.extra_generation_params[generate.PICKS_INFOTEXT_KEY].value_at(0)
    assert value == "PCharacter=ninja"
    assert generate.TEMPLATE_INFOTEXT_KEY in p.extra_generation_params
    assert all("bans" not in k.lower() for k in p.extra_generation_params)


def test_ban_lines_only_when_a_ban_changed_something():
    ev = []
    # ninja is reachable (ban path) but bans nothing in this prompt.
    expand("~ninja, ~sad, %PCharacter", BLOCKS, 0, ban_events=ev)
    assert bans.ban_lines(ev) == [] and generate.ban_console_lines([ev], [[]]) == []
    ev = []
    expand("~ninja, ~happy, ~happy", BLOCKS, 0, ban_events=ev)
    assert bans.ban_lines(ev) == ["⛔ ninja: ~happy silenced"]
    assert bans.console_line(ev) == "ninja: ~happy silenced"


def test_cycle_checks_ignore_bans():
    blocks = copy.deepcopy(BLOCKS)
    blocks["loop"] = {"category": "PLoop", "text": "~loop"}
    blocks["ninja"]["text"] = "ninja, ~loop"
    blocks["ninja"]["bans"] = ["~loop"]
    # At Generate the banned loop is silenced (never expanded) ...
    assert expand("~ninja", blocks, 0) == "ninja"
    # ... but the save-time check still sees the cycle.
    with pytest.raises(parser.BlockCycleError):
        expand("~ninja", blocks, 0, apply_bans=False)
