"""Design notes 54.11 step 3c: the Forge Couple path on engine v2 lines (engine.expand_lines through
picks.expand_one / expansion.expand_positive(couple=...)): regions from inside blocks (%PPose), the region
marker setting (54.7 / 54.10, R3), ADetailer plans from the final structure, non-routed ADetailer tabs over
the whole prompt (R2), Generate == preview with Couple regions, "lines" ban events in the preview."""
import copy
import json
import re

import pytest

from pb_core import ad_regions, adetailer, couple, generate, picks, preview, state, storage

BLOCKS = {
    "Hug": {"category": "PPose", "text": "2girls, hugging\n%PChar, %PEmo\n%PChar, %PEmo"},
    "Alice": {"category": "PChar", "text": "1girl, alice", "lora": "<lora:alice:0.8>",
              "adetailer": ["blue eyes", "", "", ""],
              "subs": [{"name": "armor", "text": "armor", "mode": "include", "slot": "Outfit"}]},
    "Bella": {"category": "PChar", "text": "1girl, bella", "adetailer": ["%PEmo eyes", "%PEmo, ~Alice", "", ""]},
    "Cara": {"category": "PChar", "text": "cara", "adetailer": ["grey eyes", "", "", ""]},
    "Maid": {"category": "POutfit", "text": "maid dress", "slot": "Outfit"},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
    "Light": {"category": "PBg", "text": "forest", "bans": ["~sad"], "adetailer": ["soft light", "", "", ""]},
}
POSE = "masterpiece, %PPose"
BASIC_FIRST = {"separator": "\n", "background": "first"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})
    monkeypatch.setattr(state, "warned", set())


def load(blocks=BLOCKS):
    return lambda: json.loads(json.dumps(blocks))


def couple_args(direction="Horizontal", background="First Line", separator=""):
    # Forge Couple 7.1.0 ui() order (see tests/test_couple.py); Common Prompts "off".
    return [True, True, "Basic", separator, direction, background, 0.5, [[0, 0.5, 0, 1, 1]], "off",
            False, True, None, -1, -1, 0.5, "", False]


def couple_payload(direction="Horizontal", background="First Line", separator=""):
    return {"enable": True, "compatibility": True, "mode": "Basic", "separator": separator,
            "direction": direction, "background": background}


def ad_payload(prompt="", model="face_yolov8n.pt"):
    return {"enable": True, "tab_enable": True, "model": model, "prompt": prompt}


class Script:
    def __init__(self, title, args_from, args_to):
        self._title, self.args_from, self.args_to, self.filename = title, args_from, args_to, "x.py"

    def title(self):
        return self._title


class Runner:
    def __init__(self, scripts):
        self.alwayson_scripts = scripts


class FakeP:
    def __init__(self, prompt, cargs=None, n=1, hires=True, installed=True):
        self.prompt = prompt
        self.negative_prompt = "lowres"
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [self.negative_prompt] * n
        if hires:
            self.all_hr_prompts = [prompt] * n
            self.all_hr_negative_prompts = [self.negative_prompt] * n
        self.iteration, self.batch_index, self.batch_size = 0, 0, 1
        self.enable_hr = False
        cargs = couple_args() if cargs is None else cargs
        scripts = [Script("PromptBlocks", 0, 3)]
        if installed:
            scripts.append(Script("Forge Couple", 3, 3 + len(cargs)))
        self.scripts = Runner(scripts)
        self.script_args = [7, True, True] + list(cargs)


class FakeArgs:
    def __init__(self, ad_prompt, model="face_yolov8n.pt"):
        self.ad_prompt, self.ad_negative_prompt, self.ad_model = ad_prompt, "neg", model


class FakeADetailer:
    """ADetailer's get_prompt ([SEP] split, empty part -> main prompt) and tab loop (as test_ad_regions)."""

    def __init__(self):
        self.seen = []

    def title(self):
        return "ADetailer"

    def get_prompt(self, p, args):
        i = p.iteration * p.batch_size + p.batch_index
        parts = re.split(r"\s*\[SEP\]\s*", args.ad_prompt)
        return [p.all_prompts[i] if not x else x.replace("[PROMPT]", p.all_prompts[i]) for x in parts], ["neg"]

    def _postprocess_image_inner(self, p, pp, args, *, n=0):
        self.seen.append((n, self.get_prompt(p, args)[0]))
        return True


def generate_run(p, seed=7, blocks=BLOCKS, couple_enabled=True, keep=False, marker=None, add_ad=True):
    ad = FakeADetailer()
    generate.process(p, "txt2img", (seed, add_ad, keep), load(blocks),
                     hook_ready=lambda: adetailer.install(ad, lambda *a: None), log=lambda *a: None,
                     couple_enabled=couple_enabled, region_marker=marker)
    return ad


def hook_parts(p, ad, tabs):
    """What ADetailer gets for image 0 per tab (FakeArgs list)."""
    ad.seen.clear()
    for n, args in enumerate(tabs):
        ad._postprocess_image_inner(p, None, args, n=n)
    return [parts for _, parts in ad.seen]


# ------------------------------------------------------------------ %PPose: lines from inside a block

def test_pose_block_lines_give_regions_infotext_and_routed_face_plans():
    for seed in range(10):
        p = FakeP(POSE)
        ad = generate_run(p, seed)
        text = p.all_prompts[0]
        assert len(text.split("\n")) == 3 and p.all_hr_prompts[0] == text
        assert p.extra_generation_params[generate.REGIONS_INFOTEXT_KEY] == "basic horizontal, background first"
        assert p.extra_generation_params[generate.RNG_INFOTEXT_KEY] == "2"
        plan = getattr(p, adetailer.REGIONS_ATTR)[0]
        lines = [x.strip() for x in text.split("\n")]
        # Automatic per-face prompt: background line + own line, subject counts and LoRAs removed.
        assert plan.bases == [ad_regions.face_text(lines[0], lines[1]), ad_regions.face_text(lines[0], lines[2])]
        assert all(b.startswith("masterpiece, hugging, ") for b in plan.bases)
        parts = hook_parts(p, ad, [FakeArgs("")])[0]
        assert len(parts) == 2
        for k in range(2):
            assert parts[k].startswith(plan.bases[k])
            if "1girl, alice" in lines[k + 1]:
                assert "blue eyes" in parts[k]


def test_pose_preview_regions_and_face_parts():
    for seed in range(10):
        body = preview.preview_response(POSE, seed, load=load(), couple_payload=couple_payload(),
                                        ad_payload=ad_payload(), couple_enabled=True, keep_loras=False)
        assert [r["label"] for r in body["regions"]] == ["Background", "Region 1", "Region 2"]
        assert body["regions"][0]["text"] == "masterpiece, 2girls, hugging"
        assert [r["text"] for r in body["regions"]] == [x.strip() for x in body["text"].split("\n")]
        assert len(body["ad_parts"]) == 2
        assert "notes" not in body


def test_pose_without_couple_is_one_scope():
    p = FakeP(POSE, installed=False)
    generate_run(p, 3)
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params
    assert getattr(p, adetailer.REGIONS_ATTR, None) is None
    assert p.all_prompts[0] == picks.expand_one(POSE, BLOCKS, 3).text


# ------------------------------------------------------------------ region marker setting (54.7 / 54.10)

LAYOUT = {
    "Two": {"category": "PChar", "text": "a\nb"},        # new line used for layout only
    "One": {"category": "PChar", "text": "one"},
    "Mk": {"category": "PMark", "text": "m1 MARK m2"},
}


def test_marker_changes_the_line_count():
    prompt = "q\n%PChar\n%PChar"
    four = 0
    for seed in range(60):
        unset = FakeP(prompt)
        generate_run(unset, seed, blocks=LAYOUT)
        marked = FakeP(prompt)
        generate_run(marked, seed, blocks=LAYOUT, marker="MARK")
        n_two = unset.all_prompts[0].split("\n").count("a")
        uses_two = n_two > 0
        # Marker unset: a block new line is a Couple break (one more line per pick of Two).
        assert len(unset.all_prompts[0].split("\n")) == 3 + n_two
        # Marker set: the block new line is layout (written as " "), always 3 lines.
        assert len(marked.all_prompts[0].split("\n")) == 3
        assert marked.all_hr_prompts == marked.all_prompts
        four += uses_two
        # The preview gets the same marker (server side) and gives the same text.
        body = preview.preview_response(prompt, seed, load=load(LAYOUT), couple_payload=couple_payload(),
                                        couple_enabled=True, marker="MARK")
        assert body["text"] == marked.all_prompts[0] and len(body["regions"]) == 3
    assert four > 5


def test_marker_word_is_a_break_with_couple_and_a_new_line_without():
    prompt = "q, ~Mk\nz"
    p = FakeP(prompt)
    generate_run(p, 1, blocks=LAYOUT, marker="MARK")
    assert p.all_prompts[0] == "q, m1 \n m2\nz"  # spaces around the word kept; Couple strips lines
    assert getattr(p, adetailer.REGIONS_ATTR)[0].bases == ["q, m1, m2", "q, m1, z"]
    assert p.extra_generation_params[generate.REGIONS_INFOTEXT_KEY]
    # Couple off (54.9 4.3): the marker word never reaches the model, it is written as a new line.
    p = FakeP("q, ~Mk", installed=False)
    generate_run(p, 1, blocks=LAYOUT, marker="MARK")
    assert "MARK" not in p.all_prompts[0] and p.all_prompts[0] == "q, m1 \n m2"
    assert preview.preview_response("q, ~Mk", 1, load=load(LAYOUT), marker="MARK")["text"] == p.all_prompts[0]
    # Blank marker = unset: the word stays literal text.
    for blank in (None, "", "   "):
        p = FakeP("q, ~Mk", installed=False)
        generate_run(p, 1, blocks=LAYOUT, marker=blank)
        assert p.all_prompts[0] == "q, m1 MARK m2"
        assert preview.preview_response("q, ~Mk", 1, load=load(LAYOUT), marker=blank)["text"] == "q, m1 MARK m2"


# ------------------------------------------------------------------ R2: non-routed tabs see the whole prompt

def test_non_routed_tab_uses_whole_prompt_forced_and_union_occupied():
    # Line 1: Alice, sad, Maid (Outfit occupied there); line 2: Bella, happy.
    prompt = "bg\n~Alice, ~sad, ~Maid\n~Bella, ~happy"
    p = FakeP(prompt)
    ad = generate_run(p, 5)
    face, hand = hook_parts(p, ad, [FakeArgs("x"), FakeArgs("hand", "hand_yolov8n.pt")])
    # Routed face tab: Bella's part uses HER line's forced PEmo (happy -> smile).
    assert face == ["x, blue eyes", "x, smile eyes"]
    # Non-routed tab (R2): forced = first use per category in text order of the whole prompt (sad),
    # occupied = union of every line's survivors (Outfit by Maid on line 1 -> Alice's armor left out),
    # scope ad/all.
    assert hand == ["hand, tears, 1girl, alice"]
    r = picks.expand_one(prompt, BLOCKS, 5, BASIC_FIRST)
    union = {}
    for line in r.structure["lines"]:
        for slot, who in line["own_occupied"].items():
            union.setdefault(slot, set()).update(who)
    assert r.occupied == union and "Outfit" in union
    table = getattr(p, adetailer.P_ATTR)
    assert table == adetailer.all_additions(BLOCKS, [r.uses], [5], occupied=[r.occupied])
    # The same text resolved per line (Bella's own line: happy, Outfit free) would differ.
    line = r.structure["lines"][2]
    assert adetailer.image_additions(BLOCKS, line["uses"], 5, forced=line["forced"],
                                     occupied=line["occupied"])[1] == [("Bella", "smile, 1girl, alice, armor")]


def test_vertical_tabs_use_the_whole_prompt():
    prompt = "bg\n~Alice, ~sad, ~Maid\n~Bella, ~happy"
    p = FakeP(prompt, cargs=couple_args(direction="Vertical"))
    ad = generate_run(p, 5)
    assert getattr(p, adetailer.REGIONS_ATTR, None) is None
    assert p.extra_generation_params[generate.REGIONS_INFOTEXT_KEY] == "basic vertical, background first"
    face = hook_parts(p, ad, [FakeArgs("x")])[0]
    assert face == ["x, blue eyes, tears eyes"]


# ------------------------------------------------------------------ Generate == preview with Couple regions

EQ_PROMPTS = [POSE, "bg, ~Light\n%PChar, %PEmo\n%PChar, %PEmo", "best\n~Alice, %POutfit\n~Bella, %PEmo?50",
              "%PChar\n%PChar\n~Light, %PPose"]


@pytest.mark.parametrize("prompt", EQ_PROMPTS)
@pytest.mark.parametrize("keep", [False, True])
def test_generate_and_preview_agree_with_couple_regions(prompt, keep, monkeypatch):
    captured = []
    original = ad_regions.build_plans

    def spy(blocks, structures, *a, **k):
        captured.append(copy.deepcopy(structures))
        return original(blocks, structures, *a, **k)

    monkeypatch.setattr(ad_regions, "build_plans", spy)
    for seed in (0, 3, 17, 4242):
        captured.clear()
        p = FakeP(prompt)
        ad = generate_run(p, seed, keep=keep)
        body = preview.preview_response(prompt, seed, load=load(), couple_payload=couple_payload(),
                                        ad_payload=ad_payload(""), couple_enabled=True, keep_loras=keep)
        r = picks.expand_one(prompt, BLOCKS, seed, BASIC_FIRST)
        # Text and picks.
        assert body["text"] == p.all_prompts[0] == p.all_hr_prompts[0] == r.text
        assert state.last_picks["txt2img"] == r.picks
        structure = captured[0][0]
        assert structure["kind"] == r.structure["kind"]
        if structure["kind"] != "regions":
            assert "regions" not in body
            continue
        # Per-line texts and occupied slots: the structure Generate routed with is the preview's.
        assert body["regions"] == preview.region_lines(structure)
        assert body["region_slots"] == preview.region_slots(structure)
        assert [line["occupied"] for line in structure["lines"]] == \
            [line["occupied"] for line in r.structure["lines"]]
        # ADetailer face plans: what the hook hands ADetailer's 1st (face) tab == the preview's face lines.
        p.batch_index = 0
        parts = hook_parts(p, ad, [FakeArgs("")])[0]
        assert [x["text"] for x in body["ad_parts"]] == parts
        # The "every face" tabs: Generate's table == the preview's list (tab 1 shown per face instead).
        table = getattr(p, adetailer.P_ATTR)
        want = [t for t in (adetailer.preview_entries(table[0]) if table else []) if t["tab"] != 1]
        assert body["adetailer"]["tabs"] == want


# ------------------------------------------------------------------ "lines" ban events in the preview

def test_preview_renders_lines_ban_events():
    blocks = {
        "Hug": {"category": "PPose", "text": "2girls, hugging\n%PChar\n%PChar"},
        "Alice": {"category": "PChar", "text": "alice"},
        "Bella": {"category": "PChar", "text": "bella"},
        "Duo2": {"category": "PScene", "text": "duo\nsolo"},
        "Solo": {"category": "PScene", "text": "solo"},
        "Zen": {"category": "PZen", "text": "zen", "bans": ["~Duo2"]},
    }
    found = 0
    for seed in range(60):
        body = preview.preview_response("~Zen, ~Hug, %PScene", seed, load=load(blocks),
                                        couple_payload=couple_payload(background="Last Line"), couple_enabled=True)
        assert len(body["regions"]) == 3
        if any("would add Couple lines" in line for line in body["bans"]):
            found += 1
            assert "⛔ ~Duo2 skipped in %PScene: it would add Couple lines" in body["bans"]
    assert found > 5


def test_couple_infotext_from_structure_not_template():
    # The template has the separator but too few lines for Couple (background First Line needs 3):
    # no regions key (before step 3c it was written from the template separator).
    p = FakeP("bg\n~Alice")
    generate_run(p, 1)
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params
    assert couple.infotext({"mode": "basic", "direction": "horizontal", "background": None})


# ------------------------------------------------------------------ marker in negatives and ADetailer texts (54.9 4.3)

MARKED = {
    "Mk": {"category": "PMark", "text": "m1 MARK m2"},
    "Face": {"category": "PFace", "text": "face", "adetailer": ["~Mk", "", "", ""]},
    "Alice": {"category": "PChar", "text": "alice", "adetailer": ["~Mk, eyes", "", "", ""]},
    "Bella": {"category": "PChar", "text": "bella"},
}


def with_negative(p, negative):
    p.negative_prompt = negative
    p.all_negative_prompts = [negative] * len(p.all_prompts)
    p.all_hr_negative_prompts = [negative] * len(p.all_prompts)
    return p


def test_marker_in_negative_prompts_is_a_new_line():
    from pb_core import expansion
    neg = "MARK, lowres, ~Mk"  # template text stays as written
    assert expansion.expand_negative(neg, MARKED, 1, marker="MARK")[0] == "MARK, lowres, m1 \n m2"
    for couple_on in (False, True):
        p = with_negative(FakeP("~Face", installed=couple_on), neg)
        generate_run(p, 1, blocks=MARKED, marker="MARK")
        assert p.all_negative_prompts == p.all_hr_negative_prompts == ["MARK, lowres, m1 \n m2"]


def test_marker_in_adetailer_texts_is_a_new_line():
    from pb_core import expansion
    kw = dict(block="Face", tab=0, forced=None, occupied=None, bans=None)
    assert expansion.ad_text("~Mk", MARKED, 1, marker="MARK", **kw) == "m1 \n m2"
    # Couple off: the "every face" table.
    p = FakeP("~Face", installed=False)
    generate_run(p, 1, blocks=MARKED, marker="MARK")
    assert getattr(p, adetailer.P_ATTR)[0][0] == [("Face", "m1 \n m2")]
    body = preview.preview_response("~Face", 1, load=load(MARKED), marker="MARK")
    assert body["adetailer"]["tabs"][0]["items"] == [{"block": "Face", "text": "m1 \n m2"}]
    # Couple regions: the routed region texts too (bg line + Alice / Bella lines).
    p = FakeP("~Face\n~Alice\n~Bella")
    generate_run(p, 1, blocks=MARKED, marker="MARK")
    plan = getattr(p, adetailer.REGIONS_ATTR)[0]
    assert plan.additions[0] == [[("Face", "m1 \n m2"), ("Alice", "m1 \n m2, eyes")], [("Face", "m1 \n m2")]]
    body = preview.preview_response("~Face\n~Alice\n~Bella", 1, load=load(MARKED), couple_payload=couple_payload(),
                                    ad_payload=None, couple_enabled=True, marker="MARK")
    assert [x["text"] for x in body["ad_parts"]] == ["+ m1 \n m2, m1 \n m2, eyes", "+ m1 \n m2"]


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_marker_unset_is_byte_identical_in_negatives_and_adetailer(blank):
    from pb_core import expansion
    neg = "MARK, lowres, ~Mk"
    assert expansion.expand_negative(neg, MARKED, 1, marker=blank) == expansion.expand_negative(neg, MARKED, 1)
    assert expansion.expand_negative(neg, MARKED, 1)[0] == "MARK, lowres, m1 MARK m2"
    kw = dict(block="Face", tab=0, forced=None, occupied=None, bans=None)
    assert expansion.ad_text("~Mk", MARKED, 1, marker=blank, **kw) == expansion.ad_text("~Mk", MARKED, 1, **kw)
    for prompt, couple_on in (("~Face", False), ("~Face\n~Alice\n~Bella", True)):
        a = with_negative(FakeP(prompt, installed=couple_on), neg)
        generate_run(a, 1, blocks=MARKED, marker=blank)
        b = with_negative(FakeP(prompt, installed=couple_on), neg)
        generate_run(b, 1, blocks=MARKED)
        assert a.all_negative_prompts == b.all_negative_prompts == ["MARK, lowres, m1 MARK m2"]
        assert a.all_prompts == b.all_prompts
        assert getattr(a, adetailer.P_ATTR) == getattr(b, adetailer.P_ATTR)
        assert repr(getattr(a, adetailer.REGIONS_ATTR, None)) == repr(getattr(b, adetailer.REGIONS_ATTR, None))
        pa = preview.preview_response(prompt, 1, load=load(MARKED), marker=blank)
        pb = preview.preview_response(prompt, 1, load=load(MARKED))
        assert json.dumps(pa) == json.dumps(pb)
