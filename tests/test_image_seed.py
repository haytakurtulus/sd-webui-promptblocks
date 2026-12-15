"""Per-image PromptBlocks seed in the infotext (design notes section 42 A, B): image i stores base + i, the
grid (use_main_prompt) gets image 0's values, and the stored seed reproduces that image's prompt."""

import copy

import pytest

from pb_core import generate, picks, state

BLOCKS = {
    **{f"c{i}": {"category": "PChar", "text": f"char {i}", "subs": [
        {"name": "a", "text": f"sub {i}", "mode": "random", "slot": None, "chance": 50}]} for i in range(6)},
    **{f"e{i}": {"category": "PEmo", "text": f"emo {i}, %PBg"} for i in range(6)},
    **{f"b{i}": {"category": "PBg", "text": f"bg {i}"} for i in range(6)},
}
TEMPLATE = "%PChar, %PEmo, %PBg, scenery"
NEGATIVE = "%PBg, lowres"
KEY = generate.SEED_INFOTEXT_KEY


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


class FakeP:
    def __init__(self, n_iter=1, batch_size=1, prompt=TEMPLATE):
        self.prompt, self.n_iter, self.batch_size = prompt, n_iter, batch_size
        self.iteration = 0
        self.extra_generation_params = {}
        n = n_iter * batch_size
        self.all_prompts = self.all_hr_prompts = [prompt] * n
        self.all_negative_prompts = self.all_hr_negative_prompts = [NEGATIVE] * n

    def batch(self, it):
        self.iteration = it
        return self.all_prompts[it * self.batch_size:(it + 1) * self.batch_size]


def run(p, seed):
    generate.process(p, "txt2img", (seed, True), lambda: BLOCKS, hook_ready=lambda: False, log=lambda *a: None)
    return p


def infotext(p, key, all_prompts, index=0, use_main_prompt=False):
    # Forge's create_infotext(): use_main_prompt forces index 0; callables get **locals().
    if use_main_prompt:
        index = 0
    value = p.extra_generation_params.get(key)
    return value(**locals()) if callable(value) else value


def lists(p):
    return [p.all_prompts, p.all_negative_prompts, p.all_hr_prompts, p.all_hr_negative_prompts]


@pytest.mark.parametrize("base", [0, 41, 2**32 - 2])
def test_each_batch_image_stores_base_plus_i(base):
    p = run(FakeP(3, 2), base)
    want = [str(base + i) for i in range(6)]
    per_image = [infotext(p, KEY, p.batch(it), i) for it in range(3) for i in range(2)]
    assert per_image == want
    assert [infotext(p, KEY, p.all_prompts, g) for g in range(6)] == want


@pytest.mark.parametrize("base", [0, 7])
def test_single_image_stores_base(base):
    p = run(FakeP(), base)
    assert infotext(p, KEY, p.all_prompts) == infotext(p, KEY, p.batch(0)) == str(base)


def test_grid_gets_image_0_values():
    p = run(FakeP(3, 2), 0)
    last = p.batch(2)
    picks = generate.PICKS_INFOTEXT_KEY
    picks_values = p.extra_generation_params[picks].values
    assert len(set(picks_values)) > 1 and picks_values[0] != picks_values[4]
    assert infotext(p, KEY, last, use_main_prompt=True) == "0"
    assert infotext(p, picks, last, use_main_prompt=True) == picks_values[0]
    # Without use_main_prompt the same call means image 4.
    assert infotext(p, KEY, last, 0) == "4"


def test_value_at_keeps_zero_drops_none_empty_false():
    fn = generate.ImageInfotext([0, None, "", False, "0"])
    assert [fn.value_at(i) for i in range(5)] == [0, None, None, None, "0"]
    assert fn.value_at(0) is not False
    assert generate.ImageInfotext({0: True}, lambda v: 0).value_at(0) == 0


def test_expansion_output_unchanged():
    # RNG contract: image i is expanded with seed base + i in all four lists (section 54: keyed engine v2,
    # positive scope pos/main for main + hires (picks.expand_one), neg/main for both negatives).
    p = run(FakeP(3, 2), 41)
    seeds = [41 + i for i in range(6)]
    assert p.all_prompts == p.all_hr_prompts == [picks.expand_one(TEMPLATE, BLOCKS, s).text for s in seeds]
    neg = generate.expand_negative_list([NEGATIVE] * 6, seeds, BLOCKS)
    assert p.all_negative_prompts == p.all_hr_negative_prompts == neg


@pytest.mark.parametrize("base", [0, 41, -1])
def test_round_trip_reproduces_image_i(base):
    p = run(FakeP(3, 2), base)
    assert len(set(p.all_prompts)) > 1
    template = p.extra_generation_params[generate.TEMPLATE_INFOTEXT_KEY]
    for it in range(3):
        sl = p.batch(it)
        for i in range(2):
            g = it * 2 + i
            stored = infotext(p, KEY, sl, i)
            # Forge's paste converts the text with float() for an int field.
            q = run(FakeP(prompt=template), float(stored))
            assert [x[0] for x in lists(q)] == [x[g] for x in lists(p)]
            assert infotext(q, KEY, q.all_prompts) == stored


def test_rerun_guard_keeps_the_seed_key():
    p = run(FakeP(3, 2), 41)
    before = p.extra_generation_params[KEY]
    c = copy.copy(p)  # ADetailer: p.scripts.process(copy(p)) on the expanded prompts
    expanded = list(p.all_prompts)
    run(c, 99)
    assert c.all_prompts == expanded and p.extra_generation_params[KEY] is before
    assert before.values == [str(41 + i) for i in range(6)]
    p.iteration = 2
    assert infotext(p, KEY, p.batch(2), 1) == "46"


def test_no_seed_key_when_nothing_expanded():
    p = FakeP(prompt="plain")
    p.all_negative_prompts = ["lowres"]
    assert KEY not in run(p, 5).extra_generation_params
