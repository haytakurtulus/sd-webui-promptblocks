"""Section 52 step C: ADetailer [SEP] routing per Forge Couple region + automatic per-face prompts
(pb_core/ad_regions.py, the hook in adetailer.py, generate.process()). Section 54 step 3c: the plans come
from the final line structure of engine.expand_lines (picks.expand_one with a regions dict), so lines from
inside blocks are regions too."""
import copy
import re

import pytest

from pb_core import ad_regions, adetailer, engine, generate, picks, state, storage

BLOCKS = {
    "Alice": {"category": "PChar", "text": "1girl, alice, blonde hair", "lora": "<lora:alice:0.8>",
              "adetailer": ["blue eyes", "", "alice hands", ""]},
    "Bella": {"category": "PChar", "text": "1girl, bella, red hair", "adetailer": ["green eyes", "", "", ""]},
    "Cara": {"category": "PChar", "text": "cara", "adetailer": ["grey eyes", "", "", ""]},
    "Light": {"category": "PBg", "text": "forest", "adetailer": ["soft light", "", "", ""]},
    "happy": {"category": "PEmo", "text": "smile", "adetailer": ["happy face", "", "", ""]},
    "sad": {"category": "PEmo", "text": "tears", "adetailer": ["sad face", "", "", ""]},
}
EXAMPLE = "masterpiece, 2girls, forest\n2girls, ~Alice\n2girls, ~Bella"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


# ------------------------------------------------------------------------------------- subject counts

@pytest.mark.parametrize("item", [
    "1girl", "2girls", " 6+girls ", "1boy", "3boys", "1other", "2others", "10+boys", "2GIRLS",
    "multiple girls", "Multiple Boys", "multiple others", "couple", "group",
    "(2girls)", "((2girls))", "(2girls:1.2)", "[1boy]", "( 2girls : 1.2 )", "(multiple girls:0.8)",
])
def test_subject_count_items(item):
    assert ad_regions.is_subject_count(item)


@pytest.mark.parametrize("item", [
    "solo", "girl", "girls", "1girl smiling", "2 girls", "multiple_girls", "couple of cats", "group photo",
    "blonde hair", "", "(2girls", "1girl:1.2",
])
def test_not_subject_count_items(item):
    assert not ad_regions.is_subject_count(item)


@pytest.mark.parametrize("text,expected", [
    ("masterpiece, 2girls, forest", "masterpiece, forest"),
    ("2girls, 1girl, alice, blonde hair", "alice, blonde hair"),
    ("solo, 1girl", "solo"),
    ("1girl", ""),
    ("a, (2girls:1.2), ,b, multiple girls,", "a,b"),
    ("a,  ,  b", "a,  b"),
    ("", ""),
])
def test_strip_subject_counts(text, expected):
    result = ad_regions.strip_subject_counts(text)
    assert result == expected
    assert not re.search(r",\s*,", result)


def test_face_text_removes_loras_and_counts():
    assert ad_regions.face_text("masterpiece, 2girls, <lora:x:1>", "1girl, <lora:y:0.5>, bella") == \
        "masterpiece, bella"
    assert ad_regions.face_text(None, "1girl, bella") == "bella"
    assert ad_regions.face_text("2girls", "1girl") == ""


def test_split_parts_is_adetailers_rule():
    assert ad_regions.split_parts("a [SEP] b[SEP]c  [SEP]  ") == ["a", "b", "c", ""]
    assert ad_regions.split_parts("") == [""]


# ------------------------------------------------------------------------------------- plans (pure)

def expand(prompt, seed=3, background="first", blocks=BLOCKS):
    """The image's positive prompt as at Generate with Couple Basic (picks.expand_one, engine v2 lines)."""
    return picks.expand_one(prompt, blocks, seed, {"separator": "\n", "background": background})


def plan_for(prompt, background="first", seed=3, with_additions=True, blocks=BLOCKS, keep_loras=True):
    r = expand(prompt, seed, background, blocks)
    return ad_regions.image_plan(blocks, r.structure, r.text, seed, with_additions=with_additions,
                                 keep_loras=keep_loras)


def test_region_index_and_common_region():
    plan = plan_for("~Light, 2girls\n~Alice\n~Bella")
    # tab 1st: region 0 gets the common block + Alice, region 1 the common block + Bella
    assert plan.additions[0] == [[("Light", "soft light"), ("Alice", "blue eyes")],
                                 [("Light", "soft light"), ("Bella", "green eyes")]]
    assert plan.additions[2] == [[("Alice", "alice hands")], []]


def test_background_last_and_none():
    plan = plan_for("~Alice\n~Bella\n~Light", background="last")
    assert plan.additions[0] == [[("Alice", "blue eyes"), ("Light", "soft light")],
                                 [("Bella", "green eyes"), ("Light", "soft light")]]
    plan = plan_for("~Alice\n~Bella\n~Cara", background=None)
    assert [a for a in plan.additions[0]] == [[("Alice", "blue eyes")], [("Bella", "green eyes")],
                                              [("Cara", "grey eyes")]]
    assert plan.bases == ["alice, blonde hair", "bella, red hair", "cara"]


def test_same_block_in_two_regions_and_dedup_inside_a_part():
    plan = plan_for("x\n~Alice, ~Alice.nothing, ~Alice\n~Alice")
    assert plan.additions[0] == [[("Alice", "blue eyes")], [("Alice", "blue eyes")]]


def test_category_in_adetailer_text_resolves_per_region():
    # %PEmo inside an ADetailer text = the %PEmo pick of the part's OWN region (common + region k uses).
    # Section 54 step 3c: property over seeds instead of one random.Random(7) vector.
    blocks = copy.deepcopy(BLOCKS)
    blocks["Alice"]["adetailer"] = ["%PEmo eyes", "", "", ""]
    blocks["Bella"]["adetailer"] = ["%PEmo look", "", "", ""]
    prompt = "bg\n~Alice, %PEmo\n~Bella, %PEmo"
    differ = 0
    for seed in range(40):
        r = expand(prompt, seed, blocks=blocks)
        own = [next(u["block"] for u in line["uses"] if u["block"] in ("happy", "sad"))
               for line in r.structure["lines"][1:]]
        plan = ad_regions.image_plan(blocks, r.structure, r.text, seed)
        assert plan.additions[0] == [
            [("Alice", blocks[own[0]]["text"] + " eyes"), (own[0], blocks[own[0]]["adetailer"][0])],
            [("Bella", blocks[own[1]]["text"] + " look"), (own[1], blocks[own[1]]["adetailer"][0])]]
        differ += own[0] != own[1]
    assert differ > 5


def test_bans_of_another_region_do_not_reach_a_part():
    blocks = copy.deepcopy(BLOCKS)
    blocks["Alice"]["adetailer"] = ["~happy, blue eyes", "", "", ""]
    blocks["Bella"]["bans"] = ["%PEmo"]
    prompt = "bg\n~Alice\n~Bella"
    r = expand(prompt, 1, blocks=blocks)
    plan = ad_regions.image_plan(blocks, r.structure, r.text, 1)
    assert plan.additions[0][0] == [("Alice", "smile, blue eyes")]
    # whole image resolution (non-routed tabs, 54.11 R2): Bella's ban silences ~happy in Alice's text
    assert adetailer.image_additions(blocks, r.uses, 1, occupied=r.occupied)[0][0] == ("Alice", "blue eyes")


def test_no_plan_without_regions_and_block_lines_are_regions():
    assert plan_for("~Alice, ~Bella") is None
    assert ad_regions.image_plan(BLOCKS, None, "x", 1) is None
    # Section 54.6 (step 3c): a block text with a new line is structural, its lines are regions too
    # (before: "mismatched lines" -> no plan). bg + alice + extra line + bella = 1 + 3 regions.
    blocks = copy.deepcopy(BLOCKS)
    blocks["Alice"]["text"] = "alice\nextra line"
    plan = plan_for("bg\n~Alice\n~Bella", seed=1, blocks=blocks)
    assert plan.bases == ["bg, alice", "bg, extra line", "bg, bella, red hair"]
    assert plan.additions[0] == [[("Alice", "blue eyes")], [], [("Bella", "green eyes")]]
    # Fewer lines than Couple needs (2 with a background line): Couple switches itself off for the
    # generation (54.6), so there are no regions and no plan (before: one region).
    assert plan_for("bg\n~Alice") is None
    assert plan_for("bg\n~Alice", background=None).bases == ["bg", "alice, blonde hair"]


def test_without_additions_only_bases():
    plan = plan_for(EXAMPLE, with_additions=False)
    assert plan.additions == [[[], []] for _ in range(adetailer.TABS)]
    assert plan.bases == ["masterpiece, forest, alice, blonde hair", "masterpiece, forest, bella, red hair"]


# ------------------------------------------------------------------------------------- route()

def test_route_empty_prompt_builds_automatic_parts():
    plan = plan_for(EXAMPLE)
    parts, applied = plan.route(0, "", [plan.main])
    assert ad_regions.SEP_JOINER.join(parts) == (
        "masterpiece, forest, alice, blonde hair, blue eyes [SEP] masterpiece, forest, bella, red hair, green eyes")
    assert isinstance(applied, adetailer.PartAdditions)
    assert applied == [[("Alice", "blue eyes")], [("Bella", "green eyes")]]
    # whitespace only counts as empty; a tab without additions still gets the automatic parts
    parts, applied = plan.route(1, "  ", ["  "])
    assert parts == plan.bases and applied is None


def test_route_empty_base_falls_back_to_main_prompt():
    plan = plan_for("2girls\n1girl\n~Bella")
    parts, _ = plan.route(1, "", [plan.main])
    assert parts == [plan.main, "bella, red hair"]


def test_route_user_prompt_fewer_parts_reuses_last_part():
    plan = plan_for("bg\n~Alice\n~Bella\n~Cara")
    parts, applied = plan.route(0, "face", ["face"])
    assert parts == ["face, blue eyes", "face, green eyes", "face, grey eyes"]
    parts, _ = plan.route(0, "a [SEP] b", ["a", "b"])
    assert parts == ["a, blue eyes", "b, green eyes", "b, grey eyes"]


def test_route_user_prompt_skip_and_extra_parts():
    plan = plan_for(EXAMPLE)
    parts, applied = plan.route(0, "[SKIP] [SEP] b [SEP] c", ["[SKIP]", "b", "c"])
    assert parts == ["[SKIP]", "b, green eyes", "c"]
    assert applied == [[], [("Bella", "green eyes")]]
    parts, applied = plan.route(0, "[SKIP]", ["[SKIP]"])
    assert parts == ["[SKIP]", "[SKIP]"] and applied is None


def test_route_user_prompt_without_additions_is_unchanged():
    plan = plan_for(EXAMPLE)
    original = ["face"]
    parts, applied = plan.route(1, "face", original)
    assert parts is original and applied is None


# ------------------------------------------------------------------------------------- infotext

def test_infotext_summary_per_part_and_old_format():
    row = [adetailer.PartAdditions([[("Alice", "blue eyes")], [], [("B", "x"), ("C", "y")]]),
           [("d", "plain")], [], adetailer.PartAdditions([[], []])]
    assert adetailer.infotext_summary(row) == "1st: blue eyes [SEP] (none) [SEP] x, y; 2nd: plain"
    assert adetailer.infotext_summary([[("a", "A"), ("b", "B")], [], [], []]) == "1st: A, B"


def test_record_applied_keeps_part_type():
    class P:
        iteration, batch_size, batch_index = 0, 1, 0
    p = P()
    setattr(p, adetailer.APPLIED_ATTR, {})
    adetailer.record_applied(p, 0, adetailer.PartAdditions([[("a", "A")], []]))
    assert isinstance(getattr(p, adetailer.APPLIED_ATTR)[0][0], adetailer.PartAdditions)


# ------------------------------------------------------------------------------------- end to end

def couple_args(direction="Horizontal", background="First Line", enable=True, mode="Basic"):
    return [enable, True, mode, "", direction, background, 0.5, [[0, 0.5, 0, 1, 1]], "{ }",
            False, True, None, -1, -1, 0.5, "", False]


class Script:
    def __init__(self, title, args_from, args_to, filename="x.py"):
        self._title, self.args_from, self.args_to, self.filename = title, args_from, args_to, filename

    def title(self):
        return self._title


class Runner:
    def __init__(self, scripts):
        self.alwayson_scripts = scripts


class FakeP:
    def __init__(self, prompts, cargs=None, installed=True, batch_size=1):
        self.prompt = prompts[0]
        self.negative_prompt = "lowres"
        self.extra_generation_params = {}
        self.all_prompts = list(prompts)
        self.all_negative_prompts = [self.negative_prompt] * len(prompts)
        self.iteration, self.batch_index, self.batch_size = 0, 0, batch_size
        self.enable_hr = False
        cargs = couple_args() if cargs is None else cargs
        scripts = [Script("PromptBlocks", 0, 3)]
        if installed:
            scripts.append(Script("Forge Couple", 3, 3 + len(cargs)))
        self.scripts = Runner(scripts)
        self.script_args = [7, True, True] + list(cargs)


class FakeArgs:
    def __init__(self, ad_prompt, model="face_yolov8n.pt"):
        self.ad_prompt = ad_prompt
        self.ad_negative_prompt = "neg"
        self.ad_model = model  # ADetailerArgs.ad_model (adetailer/args.py line 57)


class FakeADetailer:
    """ADetailer 26.2.0's get_prompt (scripts/!adetailer.py 289-327) and tab loop."""

    def __init__(self):
        self.seen = []

    def title(self):
        return "ADetailer"

    def get_prompt(self, p, args):
        i = p.iteration * p.batch_size + p.batch_index
        parts = re.split(r"\s*\[SEP\]\s*", args.ad_prompt)
        parts = [p.all_prompts[i] if not x else x.replace("[PROMPT]", p.all_prompts[i]) for x in parts]
        return parts, [args.ad_negative_prompt]

    def _postprocess_image_inner(self, p, pp, args, *, n=0):
        self.seen.append((n, self.get_prompt(p, args)[0]))
        return True

    def postprocess_image(self, p, pp, *arg_list):
        for n, args in enumerate(arg_list):
            self._postprocess_image_inner(p, pp, args, n=n)


def generate_with_hook(p, couple_enabled=True, adetailer_enabled=True, add_ad=True, keep=False, seed=7):
    ad = FakeADetailer()
    warnings = []
    generate.process(p, "txt2img", (seed, add_ad, keep), lambda: copy.deepcopy(BLOCKS),
                     hook_ready=lambda: adetailer.install(ad, warnings.append), log=lambda *a: None,
                     adetailer_enabled=adetailer_enabled, couple_enabled=couple_enabled)
    return ad, warnings


def run_images(p, ad, ad_prompts):
    seen = []
    for i in range(len(p.all_prompts)):
        p.batch_index = i
        ad.seen.clear()
        ad.postprocess_image(p, None, *[x if isinstance(x, FakeArgs) else FakeArgs(x) for x in ad_prompts])
        seen.append(list(ad.seen))
    p.batch_index = 0
    return seen


def test_example_automatic_prompt_end_to_end():
    p = FakeP([EXAMPLE])
    ad, warnings = generate_with_hook(p)
    seen = run_images(p, ad, ["", "hand"])
    # "Keep main LoRAs" off: the automatic parts keep the image's LoRA tags (like ADetailer's own fallback)
    assert seen == [[(0, ["masterpiece, forest, alice, blonde hair, blue eyes, <lora:alice:0.8>",
                          "masterpiece, forest, bella, red hair, green eyes, <lora:alice:0.8>"]),
                     (1, ["hand"])]]
    assert warnings == []
    info = p.extra_generation_params[generate.ADETAILER_INFOTEXT_KEY]
    assert info(p=p, index=0, all_prompts=p.all_prompts) == "1st: blue eyes [SEP] green eyes"


def test_example_with_lora_sync_appends_main_loras_once():
    p = FakeP([EXAMPLE])
    ad, _ = generate_with_hook(p, keep=True)
    seen = run_images(p, ad, [""])
    assert seen[0][0][1] == ["masterpiece, forest, alice, blonde hair, blue eyes, <lora:alice:0.8>",
                             "masterpiece, forest, bella, red hair, green eyes, <lora:alice:0.8>"]


def test_add_checkbox_off_means_no_routing():
    p = FakeP([EXAMPLE])
    ad, _ = generate_with_hook(p, add_ad=False)
    assert getattr(p, adetailer.REGIONS_ATTR, None) is None
    seen = run_images(p, ad, ["", "face"])
    assert seen[0] == [(0, [p.all_prompts[0]]), (1, ["face"])]
    assert generate.ADETAILER_INFOTEXT_KEY not in p.extra_generation_params


def test_add_checkbox_off_lora_sync_still_works():
    p = FakeP([EXAMPLE])
    ad, _ = generate_with_hook(p, add_ad=False, keep=True)
    seen = run_images(p, ad, ["face, <lora:face:1>"])
    assert seen[0] == [(0, ["face, <lora:alice:0.8>"])]


def test_keep_loras_off_keeps_all_main_loras_in_order_without_duplicates():
    blocks = copy.deepcopy(BLOCKS)
    blocks["Bella"]["lora"] = "<lora:bella:0.5>, <lora:alice:0.8>"
    prompt = "bg, <lora:style:1>\n~Alice\n~Bella"
    text = expand(prompt, 1, blocks=blocks).text
    for keep, tail in ((False, ", <lora:style:1>, <lora:alice:0.8>, <lora:bella:0.5>"), (True, "")):
        plan = plan_for(prompt, seed=1, blocks=blocks, keep_loras=keep)
        parts, _ = plan.route(0, "", [text])
        assert parts == ["bg, alice, blonde hair, blue eyes" + tail, "bg, bella, red hair, green eyes" + tail]
        # a user prompt is not touched by this (only the automatic parts)
        assert plan.route(0, "face", ["face"])[0] == ["face, blue eyes", "face, green eyes"]


@pytest.mark.parametrize("model,routed", [
    ("face_yolov8n.pt", True), ("FACE_yolov9c.pt", True), ("mediapipe_face_full", True),
    ("person_yolov8n-seg.pt", True), ("hand_yolov8n.pt", False), ("None", False), (None, False),
])
def test_routed_model(model, routed):
    args = FakeArgs("", model)
    if model is None:
        del args.ad_model
    assert adetailer.routed_model(args) is routed


def test_hand_tab_behaves_as_today():
    p = FakeP(["~Light\n~Alice\n~Bella"])
    ad, _ = generate_with_hook(p)
    tabs = [FakeArgs("", "face_yolov8n.pt"), FakeArgs("", "None"), FakeArgs("x", "hand_yolov8n.pt")]
    seen = run_images(p, ad, tabs)
    main = p.all_prompts[0]
    assert seen[0] == [(0, ["forest, alice, blonde hair, soft light, blue eyes, <lora:alice:0.8>",
                            "forest, bella, red hair, soft light, green eyes, <lora:alice:0.8>"]),
                       (1, [main]),
                       (2, ["x, alice hands"])]  # today's assign(): every addition of the tab, one part
    info = p.extra_generation_params[generate.ADETAILER_INFOTEXT_KEY]
    assert info(p=p, index=0, all_prompts=p.all_prompts) == \
        "1st: soft light, blue eyes [SEP] soft light, green eyes; 3rd: alice hands"


def test_user_prompt_routed_end_to_end():
    p = FakeP(["~Light\n~Alice\n~Bella"])
    ad, _ = generate_with_hook(p)
    seen = run_images(p, ad, ["face", "[SKIP] [SEP] h", "x"])
    assert seen[0] == [(0, ["face, soft light, blue eyes", "face, soft light, green eyes"]),
                       (1, ["[SKIP]", "h"]),
                       (2, ["x, alice hands", "x"])]
    info = p.extra_generation_params[generate.ADETAILER_INFOTEXT_KEY]
    assert info(p=p, index=0, all_prompts=p.all_prompts) == \
        "1st: soft light, blue eyes [SEP] soft light, green eyes; 3rd: alice hands [SEP] (none)"


def test_batch_each_image_uses_its_own_lines():
    p = FakeP(["bg\n~Alice\n~Bella", "bg\n~Cara\n~Alice"], batch_size=2)
    ad, _ = generate_with_hook(p)
    seen = run_images(p, ad, [""])
    lora = ", <lora:alice:0.8>"
    assert seen[0][0][1] == ["bg, alice, blonde hair, blue eyes" + lora, "bg, bella, red hair, green eyes" + lora]
    assert seen[1][0][1] == ["bg, cara, grey eyes" + lora, "bg, alice, blonde hair, blue eyes" + lora]


def test_image_without_separator_in_a_batch_keeps_todays_behaviour():
    p = FakeP(["bg\n~Alice\n~Bella", "~Alice, ~Bella"], batch_size=2)
    ad, _ = generate_with_hook(p)
    seen = run_images(p, ad, ["face"])
    assert seen[1] == [(0, ["face, blue eyes, green eyes"])]


CASES = [
    lambda: (FakeP([EXAMPLE], cargs=couple_args(direction="Vertical")), {}),
    lambda: (FakeP([EXAMPLE], cargs=couple_args(mode="Advanced")), {}),
    lambda: (FakeP([EXAMPLE], cargs=couple_args(enable=False)), {}),
    lambda: (FakeP([EXAMPLE], installed=False), {}),
    lambda: (FakeP([EXAMPLE]), {"couple_enabled": False}),
    lambda: (FakeP(["~Alice, ~Bella"]), {}),                         # Horizontal, but no separator
    lambda: (FakeP([EXAMPLE]), {"adetailer_enabled": False}),
    lambda: (FakeP([EXAMPLE]), {"add_ad": False}),                    # "Add ADetailer text" off
]


def outcome(make, ad_prompts):
    p, kw = make()
    ad, warnings = generate_with_hook(p, keep=True, **kw)
    seen = run_images(p, ad, ad_prompts)
    params = {k: (v(p=p, index=0, all_prompts=p.all_prompts) if callable(v) else v)
              for k, v in p.extra_generation_params.items()}
    attrs = {a: copy.deepcopy(getattr(p, a, None))
             for a in (adetailer.P_ATTR, adetailer.APPLIED_ATTR, adetailer.REGIONS_ATTR)}
    return seen, warnings, params, list(p.all_prompts), attrs


@pytest.mark.parametrize("make", CASES)
def test_not_applicable_is_todays_behaviour(make, monkeypatch):
    # Today's behaviour = the same generation with the step C routing removed (store_region_plans no-op).
    ad_prompts = ["", "face [SEP] other", "[PROMPT]"]
    now = outcome(make, ad_prompts)
    with monkeypatch.context() as m:
        m.setattr(generate, "store_region_plans", lambda *a, **k: {})
        before = outcome(make, ad_prompts)
    assert now == before
    assert now[4][adetailer.REGIONS_ATTR] is None


def test_vertical_keeps_regions_but_no_routing():
    p = FakeP(["~Alice\n~Bella"], cargs=couple_args(direction="Vertical", background="None"))
    ad, _ = generate_with_hook(p)
    assert generate.REGIONS_INFOTEXT_KEY in p.extra_generation_params
    seen = run_images(p, ad, ["face"])
    assert seen[0] == [(0, ["face, blue eyes, green eyes"])]


def test_adetailer_integration_off_no_routing_no_hook():
    p = FakeP([EXAMPLE])
    calls = []
    generate.process(p, "txt2img", (7, True, True), lambda: copy.deepcopy(BLOCKS),
                     hook_ready=lambda: calls.append(1) or True, log=lambda *a: None,
                     adetailer_enabled=False, couple_enabled=True)
    assert calls == [] and getattr(p, adetailer.REGIONS_ATTR, None) is None


def test_no_hook_no_plans_stored():
    p = FakeP([EXAMPLE])
    generate.process(p, "txt2img", (7, False, False), lambda: copy.deepcopy(BLOCKS),
                     hook_ready=lambda: False, log=lambda *a: None, couple_enabled=True)
    assert getattr(p, adetailer.REGIONS_ATTR, None) is None


def test_rerun_on_same_p_without_regions_clears_plans():
    p = FakeP([EXAMPLE])
    generate_with_hook(p)
    assert getattr(p, adetailer.REGIONS_ATTR)
    p.all_prompts = [EXAMPLE]
    p.all_negative_prompts = ["lowres"]
    generate_with_hook(p, couple_enabled=False)
    assert getattr(p, adetailer.REGIONS_ATTR, None) is None


def test_error_in_plan_disables_hook_and_returns_adetailers_parts():
    class Broken:
        def route(self, *a):
            raise RuntimeError("boom")
    ad, warnings = FakeADetailer(), []
    adetailer.install(ad, warnings.append)
    p = FakeP([EXAMPLE])
    setattr(p, adetailer.REGIONS_ATTR, {0: Broken()})
    ad.postprocess_image(p, None, FakeArgs("face"))
    assert ad.seen == [(0, ["face"])] and len(warnings) == 1
