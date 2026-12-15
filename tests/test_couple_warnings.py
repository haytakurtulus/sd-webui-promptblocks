"""Section 52 step D: console warnings for the Forge Couple integration (couple.warnings, generate.warn_once,
adetailer.face_tab_enabled, generate.process(adetailer_sort=))."""
import copy

import pytest

from pb_core import adetailer, couple, generate, state, storage

BLOCKS = {
    "Alice": {"category": "PChar", "text": "1girl, alice", "adetailer": ["blue eyes", "", "", ""]},
    "Bella": {"category": "PChar", "text": "1girl, bella", "adetailer": ["green eyes", "", "", ""]},
    "Duo": {"category": "PScene", "text": "left girl\nright girl"},  # adds a Couple line (structural, 54.6)
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
}
FIXED = "2girls, forest\n~Alice\n~Bella"   # no random pick: every image of a batch gets the same prompt
RANDOM = "2girls, forest\n~Alice, %PEmo\n~Bella, %PEmo"
LTR = couple.AD_SORT_LEFT_TO_RIGHT
PREFIX = "[PromptBlocks] "


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})
    monkeypatch.setattr(state, "warned", set())


def couple_args(enable=True, mode="Basic", separator="", direction="Horizontal", background="First Line",
                use_tile=None):
    # Forge Couple 7.1.0 ui() order (see tests/test_couple.py).
    return [enable, True, mode, separator, direction, background, 0.5, [[0, 0.5, 0, 1, 1]], "{ }",
            False, True, use_tile, -1, -1, 0.5, "", False]


def face_tabs(enable=True, model="face_yolov8n.pt", tab_enable=True):
    # ADetailer ui() order: Enable, Skip img2img, then one dict per tab.
    return [enable, False, {"ad_model": model, "ad_tab_enable": tab_enable, "ad_prompt": ""},
            {"ad_model": "None", "ad_prompt": ""}]


class Script:
    def __init__(self, title, args_from, args_to, filename="x.py"):
        self._title = title
        self.args_from, self.args_to = args_from, args_to
        self.filename = filename

    def title(self):
        return self._title


class Runner:
    def __init__(self, scripts):
        self.alwayson_scripts = scripts


class FakeP:
    def __init__(self, prompt=FIXED, n=1, batch_size=1, cargs=None, couple_installed=True, adargs=None):
        self.prompt = prompt
        self.negative_prompt = "lowres"
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [self.negative_prompt] * n
        self.batch_size = batch_size
        self.iteration = 0
        self.batch_index = 0
        own = [7, True, True]
        scripts = [Script("PromptBlocks", 0, 3)]
        args = list(own)
        if couple_installed:
            cargs = couple_args() if cargs is None else cargs
            scripts.append(Script("Forge Couple", len(args), len(args) + len(cargs), "C:/x/scripts/forge_couple.py"))
            args += list(cargs)
        if adargs is not None:
            scripts.append(Script("ADetailer", len(args), len(args) + len(adargs)))
            args += list(adargs)
        self.scripts = Runner(scripts)
        self.script_args = args


def run(p, couple_enabled=True, adetailer_enabled=True, add_ad=True, hook=True, sort=LTR):
    logs, debugs = [], []
    generate.process(p, "txt2img", (7, add_ad, True), lambda: copy.deepcopy(BLOCKS),
                     hook_ready=lambda: hook, log=logs.append, debug=lambda *a: debugs.append(a),
                     adetailer_enabled=adetailer_enabled, couple_enabled=couple_enabled, adetailer_sort=sort)
    return logs, debugs


def warned(*texts):
    return [PREFIX + t for t in texts]


SORT_NONE = couple.WARN_SORT.format(value="None")


def every_problem(**kw):
    # Vertical + face tab + batch of differing prompts + a structural block (no warning since section 54
    # step 3c) + Advanced is separate (mode), so this covers warnings 2 and 4 at once.
    # Section 54 step 3c: 4 images per batch (with batches of 2 the v2 draws of seed 7 happened to give
    # equal prompts per batch); test_every_problem_with_setting_on_for_contrast checks they differ.
    return FakeP(prompt=RANDOM + ", ~Duo", n=8, batch_size=4, adargs=face_tabs(),
                 cargs=couple_args(direction="Vertical"), **kw)


# ------------------------------------------------------------------------------------- off -> nothing

@pytest.mark.parametrize("make,enabled", [
    (lambda: every_problem(), False),                                                     # setting off
    (lambda: FakeP(cargs=couple_args(mode="Advanced")), False),                           # setting off
    (lambda: FakeP(prompt=RANDOM + ", ~Duo", n=4, batch_size=2,
                   cargs=couple_args(enable=False, direction="Vertical"), adargs=face_tabs()), True),
    (lambda: FakeP(cargs=couple_args(enable=False, mode="Advanced")), True),              # Couple disabled
    (lambda: FakeP(prompt=RANDOM + ", ~Duo", n=4, batch_size=2, couple_installed=False,
                   adargs=face_tabs()), True),                                            # not installed
    (lambda: FakeP(prompt=RANDOM + ", ~Duo", n=4, batch_size=2,
                   cargs=couple_args(use_tile=True, mode="Advanced")), True),             # Tile mode
])
def test_setting_off_or_couple_disabled_gives_no_warning(make, enabled):
    logs, debugs = run(make(), couple_enabled=enabled, sort="None")
    assert logs == []
    assert not any("warning" in str(d) for d in debugs)
    assert state.warned == set()


def test_every_problem_with_setting_on_for_contrast():
    p = every_problem()
    logs, _ = run(p, sort="None")
    assert couple.batch_differs(p.all_prompts, p.batch_size)
    assert logs == warned(couple.WARN_VERTICAL, couple.WARN_BATCH)


# ------------------------------------------------------------------------------------- 1. mode

@pytest.mark.parametrize("mode", ["Advanced", "Mask"])
def test_advanced_or_mask_mode_warns_once_per_session(mode):
    text = f"Forge Couple {mode} mode: PromptBlocks regions only work in Basic mode; blocks are picked for the " \
           f"whole prompt."
    assert couple.WARN_MODE.format(mode=mode) == text
    logs, debugs = run(FakeP(cargs=couple_args(mode=mode)))
    assert logs == warned(text)
    assert any(text in d for d in debugs)
    # A user who always works in this mode is not spammed; the debug output still gets it every time.
    logs, debugs = run(FakeP(cargs=couple_args(mode=mode)))
    assert logs == []
    assert any(text in d for d in debugs)


def test_advanced_and_mask_are_distinct_texts():
    run(FakeP(cargs=couple_args(mode="Advanced")))
    logs, _ = run(FakeP(cargs=couple_args(mode="Mask")))
    assert logs == warned(couple.WARN_MODE.format(mode="Mask"))


def test_basic_mode_without_problems_is_silent():
    logs, _ = run(FakeP(adargs=face_tabs()))
    assert logs == []


# ------------------------------------------------------------------------------------- 2. vertical

def vertical(**kw):
    return FakeP(cargs=couple_args(direction="Vertical"), **kw)


def test_vertical_with_adetailer_text_and_face_tab_warns():
    assert couple.WARN_VERTICAL == ("Basic Vertical: per-face ADetailer routing needs Horizontal; ADetailer "
                                    "texts go to every face.")
    logs, _ = run(vertical(adargs=face_tabs()))
    assert logs == warned(couple.WARN_VERTICAL)


@pytest.mark.parametrize("kw,adargs", [
    ({"add_ad": False}, face_tabs()),                      # "Add ADetailer text" off
    ({"adetailer_enabled": False}, face_tabs()),           # ADetailer integration off
    ({}, face_tabs(model="hand_yolov8n.pt")),              # no face / person tab
    ({}, face_tabs(tab_enable=False)),                     # face tab switched off
    ({}, face_tabs(enable=False)),                         # ADetailer disabled
    ({}, None),                                            # ADetailer not installed
])
def test_vertical_without_face_routing_need_is_silent(kw, adargs):
    logs, _ = run(vertical(adargs=adargs), **kw)
    assert logs == []


def test_vertical_with_unreadable_adetailer_args_warns():
    logs, _ = run(vertical(adargs=[True, False, "not a dict"]))
    assert logs == warned(couple.WARN_VERTICAL)


def test_vertical_without_separator_in_prompt_is_silent():
    logs, _ = run(vertical(prompt="~Alice, forest", adargs=face_tabs()))
    assert logs == []


def test_horizontal_never_gives_the_vertical_warning():
    logs, _ = run(FakeP(adargs=face_tabs()))
    assert couple.WARN_VERTICAL not in " ".join(logs)


# ------------------------------------------------------------------------------------- 3. sort order

@pytest.mark.parametrize("value", ["None", "Position (center to edge)", "Area (large to small)"])
def test_sort_not_left_to_right_warns_when_routing_is_active(value):
    p = FakeP(adargs=face_tabs())
    logs, _ = run(p, sort=value)
    assert getattr(p, adetailer.REGIONS_ATTR)  # step C plans stored
    text = couple.WARN_SORT.format(value=value)
    assert logs == warned(text)
    assert "faces may get the wrong character" in text
    assert "Settings -> ADetailer -> Sort bounding boxes by -> Position (left to right)" in text


def test_sort_warning_exact_text():
    assert SORT_NONE == ("ADetailer 'Sort bounding boxes by' is 'None': faces may get the wrong character's "
                         "ADetailer text. Fix: Settings -> ADetailer -> Sort bounding boxes by -> Position (left to "
                         "right).")


def test_sort_left_to_right_or_unknown_is_silent():
    assert run(FakeP(adargs=face_tabs()), sort=LTR)[0] == []
    assert run(FakeP(adargs=face_tabs()), sort=None)[0] == []


@pytest.mark.parametrize("make,kw", [
    (lambda: FakeP(), {"add_ad": False}),                                     # no routing: checkbox off
    (lambda: FakeP(), {"adetailer_enabled": False}),                          # integration off
    (lambda: FakeP(), {"hook": False}),                                       # ADetailer not hooked
    (lambda: FakeP(prompt="~Alice, forest"), {}),                             # no regions
    (lambda: FakeP(cargs=couple_args(direction="Vertical")), {"add_ad": False}),
])
def test_sort_warning_only_with_routing(make, kw):
    p = make()
    logs, _ = run(p, sort="None", **kw)
    assert not getattr(p, adetailer.REGIONS_ATTR, None)
    assert SORT_NONE not in " ".join(logs)


def test_sort_value_is_ascii_in_the_message():
    text = couple.warnings(couple.parse_args(couple_args()), [FIXED], [FIXED], 1, routed=True,
                           sort_by="Größe", used=True)[0]
    assert text.isascii()


# ------------------------------------------------------------------------------------- 4. batch

def test_batch_with_differing_prompts_warns():
    assert couple.WARN_BATCH == ("Forge Couple uses only the first prompt of a batch for its regions; images 2+ "
                                 "may not match their lines.")
    p = FakeP(prompt=RANDOM, n=8, batch_size=4)
    logs, _ = run(p)
    assert len(set(p.all_prompts[:4])) > 1
    assert logs == warned(couple.WARN_BATCH)


@pytest.mark.parametrize("make", [
    lambda: FakeP(prompt=RANDOM, n=4, batch_size=1),          # batch count 4: every batch has its own prompt
    lambda: FakeP(prompt=FIXED, n=4, batch_size=4),           # identical prompts: regions match anyway
    lambda: FakeP(prompt="%PEmo, forest", n=4, batch_size=4), # no regions used
])
def test_batch_silent_cases(make):
    assert run(make())[0] == []


def test_batch_differs_helper():
    assert couple.batch_differs(["a", "b"], 2)
    assert not couple.batch_differs(["a", "a", "b", "b"], 2)
    assert couple.batch_differs(["a", "a", "b", "c"], 2)
    assert not couple.batch_differs(["a", "b"], 1)
    assert not couple.batch_differs(["a", "b"], None)
    assert not couple.batch_differs(["a", "b"], True)
    assert not couple.batch_differs([], 4)


# ------------------------------------------------------------------------------------- 5. separator in block text

def test_block_text_with_separator_is_intended_no_warning():
    # Section 54.6 / 54.11 step 3c: a block whose text adds Couple lines is structural (its lines are real
    # regions, routed and infotext'd from the final structure), so WARN_SEPARATOR / pieces_changed are gone.
    assert not hasattr(couple, "WARN_SEPARATOR") and not hasattr(couple, "pieces_changed")
    p = FakeP(prompt="forest\n~Alice, ~Duo\n~Bella")
    logs, _ = run(p)
    assert len(p.all_prompts[0].split("\n")) == 4
    assert logs == []
    assert generate.REGIONS_INFOTEXT_KEY in p.extra_generation_params


def test_separator_inside_a_block_without_enough_lines_is_silent():
    # "~Duo, forest" gives 2 lines, Couple needs 3 with a background line: no regions, nothing to warn.
    p = FakeP(prompt="~Duo, forest")
    assert run(p)[0] == []
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params


def test_lines_from_a_block_count_as_regions_for_warnings():
    # The template has no separator, but the block's lines make regions: the Vertical warning applies.
    p = FakeP(prompt="forest, ~Duo, ~Alice\n", adargs=face_tabs(), cargs=couple_args(direction="Vertical"))
    logs, _ = run(p)
    assert generate.REGIONS_INFOTEXT_KEY in p.extra_generation_params
    assert logs == warned(couple.WARN_VERTICAL)
    # The pure function with the structure flag (generate / preview pass it).
    r = couple.parse_args(couple_args(direction="Vertical"))
    assert couple.warnings(r, ["no separator"], ["x"], 1, ad_text=True, face_tab=True, used=True) == \
        [couple.WARN_VERTICAL]
    assert couple.warnings(r, [FIXED], [FIXED], 1, ad_text=True, face_tab=True, used=False) == []


# ------------------------------------------------------------------------------------- pure couple.warnings

def test_warnings_pure_none_and_not_used():
    r = couple.parse_args(couple_args(direction="Vertical"))
    assert couple.warnings(None, [RANDOM], ["x"], 4, ad_text=True, routed=True, sort_by="None", used=True) == []
    assert couple.warnings(r, ["no lines"], ["a\nb"], 4, ad_text=True, routed=True, sort_by="None", used=False) == []
    assert couple.warnings(couple.parse_args(couple_args(enable=False)), [FIXED], [FIXED], used=True) == []
    assert couple.warnings(couple.NOT_INSTALLED, [FIXED], [FIXED], used=True) == []
    assert couple.warnings(couple.parse_args(couple_args(mode="Advanced")), [FIXED], [FIXED], used=True) == \
        [couple.WARN_MODE.format(mode="Advanced")]


def test_warnings_pure_order_and_face_tab_values():
    r = couple.parse_args(couple_args(direction="Vertical"))
    all_three = couple.warnings(r, [FIXED, FIXED], ["a\nb\nc\nd", "x\ny\nz"], 2, ad_text=True, face_tab=None,
                                routed=True, sort_by="None", used=True)
    assert all_three == [couple.WARN_VERTICAL, SORT_NONE, couple.WARN_BATCH]
    assert couple.WARN_VERTICAL in couple.warnings(r, [FIXED], [FIXED], 1, ad_text=True, face_tab=True, used=True)
    assert couple.warnings(r, [FIXED], [FIXED], 1, ad_text=True, face_tab=False, used=True) == []
    assert couple.warnings(r, [FIXED], [FIXED], 1, ad_text=False, face_tab=True, used=True) == []


def test_all_warning_texts_are_ascii():
    for text in (couple.WARN_MODE.format(mode="Advanced"), couple.WARN_VERTICAL, SORT_NONE, couple.WARN_BATCH):
        assert text.isascii()


def test_reading_mode_field():
    assert couple.parse_args(couple_args()).mode == "Basic"
    assert couple.parse_args(couple_args(mode="Mask")).mode == "Mask"
    assert couple.parse_args(couple_args(enable=False)).mode is None
    assert couple.parse_args(couple_args(use_tile=True)).mode is None
    assert couple.NOT_INSTALLED.mode is None
    assert couple.Reading(None, "x", False).mode is None  # old three-field form still works


# ------------------------------------------------------------------------------------- warn_once

def test_warn_once_each_distinct_text_once():
    logs, debugs = [], []
    generate.warn_once(["a", "b", "a"], logs.append, lambda *x: debugs.append(x))
    generate.warn_once(["b", "c"], logs.append, lambda *x: debugs.append(x))
    assert logs == ["[PromptBlocks] a", "[PromptBlocks] b", "[PromptBlocks] c"]
    assert len(debugs) == 5
    state.warned.clear()
    generate.warn_once(["a"], logs.append)
    assert logs[-1] == "[PromptBlocks] a"


def test_rerun_guard_gives_no_second_warning_check():
    p = FakeP(cargs=couple_args(mode="Advanced"))
    run(p)
    state.warned.clear()
    logs, _ = run(p)  # ADetailer's re-run on copy(p): process() is skipped entirely
    assert logs == []


# ------------------------------------------------------------------------------------- face_tab_enabled

@pytest.mark.parametrize("adargs,expected", [
    (face_tabs(), True),
    (face_tabs(model="person_yolov8n-seg.pt"), True),
    (face_tabs(model="mediapipe_face_full"), True),
    (face_tabs(model="hand_yolov8n.pt"), False),
    (face_tabs(model="None"), False),
    (face_tabs(tab_enable=False), False),
    (face_tabs(enable=False), False),
    ([{"ad_model": "face_yolov8n.pt"}], True),          # API call without the Enable flag: enabled
    ([True, False, {"ad_prompt": "x"}], False),          # model missing -> "None"
    ([True, False], None),                               # no tab dict
    (None, False),                                       # ADetailer not installed
])
def test_face_tab_enabled(adargs, expected):
    assert adetailer.face_tab_enabled(FakeP(adargs=adargs)) is expected


def test_face_tab_enabled_broken_ranges():
    p = FakeP(adargs=face_tabs())
    p.scripts.alwayson_scripts[-1].args_to = 999
    assert adetailer.face_tab_enabled(p) is None
    p = FakeP(adargs=face_tabs())
    p.scripts.alwayson_scripts[-1].args_from = None
    assert adetailer.face_tab_enabled(p) is None
    p = FakeP(adargs=face_tabs())
    p.script_args = None
    assert adetailer.face_tab_enabled(p) is None
    p = FakeP(adargs=face_tabs())
    p.scripts = None
    assert adetailer.face_tab_enabled(p) is False


# ------------------------------------------------------------------------------------- Common Prompts (review fix 5)

def test_common_prompts_definition_spanning_lines_warns_once_per_session():
    text = couple.WARN_COMMON.format(syntax="{ }")
    assert text.isascii()
    prompt = "{c: 2girls,\nforest}\n~Alice\n~Bella"
    logs, _ = run(FakeP(prompt=prompt))                     # Couple's default Syntax "{ }" (arg 8)
    assert logs == warned(text)
    logs, _ = run(FakeP(prompt=prompt))
    assert logs == []
    cargs = couple_args()
    cargs[8] = "off"
    logs, _ = run(FakeP(prompt="{d: 2girls,\nforest}\n~Alice\n~Bella", cargs=cargs))
    assert logs == []
