"""Block bans, step 3 (design notes section 38): a depth-0 %Category pick banned by a pick further right is
redrawn; mutual bans: left wins; bounded and deterministic. Engine v2 since section 54 step 3d: a redraw is the
next entry of the same keyed rank list (so it equals the pick the same seed gives without the banned block),
reported as "kept out". The v1 fix-up pass internals (parser._fix_up, bans.BanState) were removed with the v1
engine; termination / determinism on random ban graphs is tested in test_engine.py."""

import copy

from pb_core import bans, engine, generate, picks, rng, state

POSES = ["kiss_pose", "sit", "walk"]  # category_pool order (sorted by name)
CHARS = ["ninja", "saber"]

BLOCKS = {
    "kiss_pose": {"category": "PPose", "text": "kissing"},
    "sit": {"category": "PPose", "text": "sitting"},
    "walk": {"category": "PPose", "text": "walking"},
    "ninja": {"category": "PCharacter", "text": "ninja, mask", "bans": ["~kiss_pose"]},
    "saber": {"category": "PCharacter", "text": "1girl, saber"},
    "calm": {"category": "PEmotion", "text": "calm"},
}


def with_changes(**changes):
    blocks = copy.deepcopy(BLOCKS)
    for name, fields in changes.items():
        blocks.setdefault(name, {}).update(fields)
    return blocks


def expand(prompt, blocks, seed, **kw):
    return engine.expand(prompt, blocks, seed, **kw)


def without_bans(blocks):
    return {n: {k: v for k, v in b.items() if k != "bans"} for n, b in blocks.items()}


def first_picks(prompt, blocks, seed):
    # The picks `seed` gives when no ban exists (the first entry of every rank list).
    pk = []
    expand(prompt, without_bans(blocks), seed, picks=pk)
    return [p["block"] for p in pk]


def _redraw_seeds(n=400, blocks=BLOCKS):
    # Seeds whose rank lists start with kiss_pose (PPose) and ninja (PCharacter).
    return [seed for seed in range(n) if first_picks("%PPose, %PCharacter", blocks, seed) == ["kiss_pose", "ninja"]]


def _expected_redraw(seed, blocks=BLOCKS):
    # The redraw: the next entry of the PPose rank list = the pick without kiss_pose in the pool.
    rest = {n: b for n, b in without_bans(blocks).items() if n != "kiss_pose"}
    return first_picks("%PPose, %PCharacter", rest, seed)[0]


# ---------------------------------------------------------------- acceptance 1: redraw, never silenced

def test_banned_earlier_pick_is_redrawn_from_the_rest():
    seeds = _redraw_seeds()
    assert len(seeds) > 20
    got = set()
    for seed in seeds:
        want = _expected_redraw(seed)
        got.add(want)
        pk, ev, tr = [], [], []
        out = expand("%PPose, %PCharacter", BLOCKS, seed, picks=pk, ban_events=ev, trace=tr)
        assert [p["block"] for p in pk] == [want, "ninja"]
        assert not any(p.get("silenced") for p in pk)
        assert out == BLOCKS[want]["text"] + ", ninja, mask"
        assert bans.ban_lines(ev) == ["⛔ ninja: ~kiss_pose kept out of %PPose"]
        # Picks / Pin show the final pick.
        assert picks.summary(pk, tr) == f"PPose={want}, PCharacter=ninja"
        assert picks.pin_prompt("%PPose, %PCharacter", pk, BLOCKS) == (f"~{want}, ~ninja", 2)
    assert got == {"sit", "walk"}


def test_never_silenced_when_another_pose_exists():
    ninja = 0
    for seed in range(300):
        pk = []
        out = expand("%PPose, %PCharacter", BLOCKS, seed, picks=pk)
        if pk[1]["block"] == "ninja":
            ninja += 1
            assert pk[0]["block"] in ("sit", "walk") and "kissing" not in out
    assert ninja > 100


def test_redraw_keeps_the_weights_of_the_rest():
    blocks = with_changes(walk={"weight": 3})
    seeds = _redraw_seeds(4000, blocks)
    got = []
    for seed in seeds:
        pk = []
        expand("%PPose, %PCharacter", blocks, seed, picks=pk)
        assert pk[0]["block"] == _expected_redraw(seed, blocks)
        got.append(pk[0]["block"])
    assert len(got) > 80
    assert 0.62 <= got.count("walk") / len(got) <= 0.88  # weights 3 : 1 of the rest


def test_redraw_with_an_empty_pool_silences_the_token():
    blocks = {"kiss_pose": BLOCKS["kiss_pose"], "ninja": BLOCKS["ninja"]}
    ev, pk = [], []
    assert expand("%PPose, %PCharacter", blocks, 0, picks=pk, ban_events=ev) == "ninja, mask"
    assert pk[0] == {"kind": "category", "category": "PPose", "block": None, "silenced": True}
    assert bans.ban_lines(ev) == ["⛔ ninja: %PPose silenced (every block of it is banned)"]


def test_console_line_and_picks_infotext_show_the_redraw(monkeypatch):
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})

    class P:
        prompt = "%PPose, %PCharacter"
        negative_prompt = ""
        n_iter, batch_size, iteration = 1, 1, 0

        def __init__(self):
            self.extra_generation_params = {}
            self.all_prompts = [self.prompt]
            self.all_negative_prompts = [""]

    # Section 54 (engine v2, step 3b): Generate draws with keyed rank lists (scope pos/main); a redraw is
    # the next entry of the same rank list. Seeds whose PPose list starts with kiss_pose and whose
    # PCharacter list starts with ninja.
    def ranked(seed, cat, names):
        return rng.rank_weighted(seed, rng.key("pos", "main", "pick", f"{cat}#0"), [(n, 1) for n in names])

    seed = next(s for s in range(400) if ranked(s, "PPose", POSES)[0] == "kiss_pose"
                and ranked(s, "PCharacter", CHARS)[0] == "ninja")
    want = ranked(seed, "PPose", POSES)[1]
    lines, p = [], P()
    generate.process(p, "txt2img", (seed, False), lambda: BLOCKS, hook_ready=lambda: False,
                     log=lambda *a: None, debug=lambda *a: lines.append(" ".join(map(str, a))))
    ban = [ln for ln in lines if ln.startswith("bans image")]
    # v2 reports a skipped rank entry as "kept out" (engine kept_out event, 54.8), not as "redrawn".
    assert ban == ["bans image 0: ninja: ~kiss_pose kept out of %PPose"]
    assert p.extra_generation_params[generate.PICKS_INFOTEXT_KEY].value_at(0) == (
        f"PPose={want}, PCharacter=ninja")
    assert p.all_prompts == [BLOCKS[want]["text"] + ", ninja, mask"]


# ---------------------------------------------------------------- acceptance 2: mutual bans, left wins

def test_mutual_ban_pose_left_stays_and_character_never_ninja():
    blocks = with_changes(kiss_pose={"bans": ["~ninja"]})
    kiss = 0
    for seed in range(300):
        pk = []
        out = expand("%PPose, %PCharacter", blocks, seed, picks=pk)
        if pk[0]["block"] == "kiss_pose":
            kiss += 1
            assert pk[1]["block"] == "saber" and out == "kissing, 1girl, saber"
        if pk[1]["block"] == "ninja":
            assert pk[0]["block"] != "kiss_pose"
    assert kiss > 50


def test_mutual_ban_every_character_banned_silences_the_character():
    blocks = with_changes(kiss_pose={"bans": ["~ninja", "~saber"]})
    kiss = 0
    for seed in range(100):
        pk = []
        out = expand("%PPose, %PCharacter", blocks, seed, picks=pk)
        if pk[0]["block"] == "kiss_pose":
            kiss += 1
            assert out == "kissing" and pk[1]["silenced"]
    assert kiss > 10


def test_mutual_ban_through_categories_left_wins():
    blocks = with_changes(ninja={"bans": ["%PPose"]}, kiss_pose={"bans": ["%PCharacter"]})
    for seed in range(100):
        pk = []
        out = expand("%PPose, %PCharacter", blocks, seed, picks=pk)
        if pk[0].get("block") == "kiss_pose":
            assert out == "kissing" and pk[1]["silenced"]
        elif pk[1].get("block") == "ninja":
            # ninja bans the whole %PPose: no redraw possible -> the pose is silenced.
            assert out == "ninja, mask" and pk[0]["silenced"]


# ---------------------------------------------------------------- acceptance 3: all active bans

def test_redraw_honours_bans_of_explicit_calls():
    blocks = with_changes(kiri={"category": "PExtra", "text": "kiri", "bans": ["~sit"]})
    ninja = 0
    for seed in range(200):
        pk = []
        out = expand("%PPose, %PCharacter, ~kiri", blocks, seed, picks=pk)
        assert pk[0]["block"] != "sit"
        if pk[1]["block"] == "ninja":
            ninja += 1
            assert pk[0]["block"] == "walk" and out == "walking, ninja, mask, kiri"
    assert ninja > 50


def test_redraw_honours_bans_of_other_picks():
    blocks = with_changes(calm={"bans": ["~walk"]})
    hit = 0
    for seed in range(400):
        pk, ev = [], []
        expand("%PPose, %PCharacter, %PEmotion", blocks, seed, picks=pk, ban_events=ev)
        if pk[1]["block"] == "ninja":
            assert pk[0]["block"] == "sit"
            if "⛔ ninja: ~kiss_pose kept out of %PPose" in bans.ban_lines(ev):
                hit += 1
    assert hit > 5


def test_redraw_honours_a_category_ban_by_silencing():
    blocks = with_changes(calm={"bans": ["%PPose"]})
    ev, pk = [], []
    assert expand("%PPose, %PEmotion", blocks, 0, picks=pk, ban_events=ev) == "calm"
    assert pk[0]["silenced"] and bans.ban_lines(ev) == ["⛔ calm: %PPose silenced"]


# ---------------------------------------------------------------- acceptance 4: bounded, deterministic

def test_chain_redrawn_pick_bans_a_pick_further_right_which_is_silenced():
    # x1 is banned by z1 (right) -> redrawn to x2; x2 bans z1, so %Z (only z1) is silenced. Engine v2: a rank
    # cursor never moves back, so x2 stays although its banner z1 died; no event is reported for that
    # redraw (known residual, engine.py docstring).
    blocks = {"x1": {"category": "X", "text": "x1"}, "x2": {"category": "X", "text": "x2", "bans": ["~z1"]},
              "z1": {"category": "Z", "text": "z1", "bans": ["~x1"]}}
    hit = 0
    for seed in range(50):
        pk, ev = [], []
        out = expand("%X, %Z", blocks, seed, picks=pk, ban_events=ev)
        if first_picks("%X, %Z", blocks, seed)[0] == "x1":
            hit += 1
            assert out == "x2" and pk[0]["block"] == "x2" and pk[1]["silenced"]
            assert bans.ban_lines(ev) == ["⛔ x2: %Z silenced (every block of it is banned)"]
        else:
            # x2 picked first: its bans keep z1 out of %Z, which is then empty.
            assert out == "x2" and pk[1]["silenced"]
    assert hit > 10


def test_chain_redrawn_pick_bans_a_pick_to_its_left_too():
    # w1 | x1 banned by y1 -> redrawn to x2, x2 bans w1 (left). Engine v2 (design notes 54): an ALIVE banner
    # silences its targets wherever they stand (left wins only breaks ban cycles), so w1 is silenced in both
    # cases (v1: a redrawn pick never affected a pick to its left). No loop.
    blocks = {"w1": {"category": "W", "text": "w1"},
              "x1": {"category": "X", "text": "x1"}, "x2": {"category": "X", "text": "x2", "bans": ["~w1"]},
              "y1": {"category": "Y", "text": "y1", "bans": ["~x1"]}}
    hit = 0
    for seed in range(50):
        if first_picks("%W, %X, %Y", blocks, seed)[1] == "x1":
            hit += 1
            assert expand("%W, %X, %Y", blocks, seed) == "x2, y1"
        else:
            # x2 drawn by the selection pass is an ordinary banner further right: w1 is redrawn, its
            # pool (only w1) is empty -> silenced.
            assert expand("%W, %X, %Y", blocks, seed) == "x2, y1"
    assert hit > 10


def test_chain_a_bans_b_redraw_c_bans_a_finishes():
    # A bans B; the redraw of B gives C; C bans A.
    blocks = {"b": {"category": "K1", "text": "b"}, "c": {"category": "K1", "text": "c", "bans": ["~a"]},
              "a": {"category": "K2", "text": "a", "bans": ["~b"]},
              "a2": {"category": "K2", "text": "a2"}}
    outputs = set()
    for seed in range(100):
        pk, ev = [], []
        out = expand("%K1, %K2, %K1", blocks, seed, picks=pk, ban_events=ev)
        assert out == expand("%K1, %K2, %K1", blocks, seed)
        assert sum(1 for e in ev if e["kind"] in ("redrawn", "kept_out")) <= 3
        outputs.add(out)
    assert len(outputs) > 1
