"""Design notes section 56 step 2: the per-block Forge Couple switch wired into Generate (generate.process,
two passes, p.script_args rewrite + restore, infotext, console) and the preview (preview.preview_response).
Fake `p` objects as in tests/test_couple.py; blocks carry blocks.json-level "couple" fields."""
import copy

import pytest

from pb_core import adetailer, couple, couple_switch, expansion, generate, picks, preview, state, storage

ON_FIRST = {"enable": True, "direction": "horizontal", "background": "first", "background_weight": 0.5}
BLOCKS = {
    "Alice": {"category": "PChar", "text": "alice", "adetailer": ["blue eyes", "", "", ""]},
    "Bella": {"category": "PChar", "text": "bella", "adetailer": ["green eyes", "", "", ""]},
    # Multi-line pose: block new lines are Couple breaks (Couple's default separator, a new line).
    "Duo": {"category": "PPose", "text": "2girls\n~Alice\n~Bella", "couple": ON_FIRST},
    "Solo": {"category": "PSolo", "text": "1girl\nstanding", "couple": {"enable": False}},
    "Lonely": {"category": "PLone", "text": "just one line", "couple": dict(ON_FIRST, background=None)},
    "Plain": {"category": "PPose", "text": "sitting"},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
}
NEG = "lowres, %PEmo"
ON_SUMMARY = "on by ~Duo (Horizontal, First Line, 0.5)"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


def couple_args(enable=False, disable_hr=True, mode="Basic", separator="", direction="Horizontal",
                background="None", weight=0.5, use_tile=None):
    # Forge Couple 7.1.0 ui() order: 11 components + 6 tile args.
    return [enable, disable_hr, mode, separator, direction, background, weight, [[0, 0.5, 0, 1, 1]], "{ }",
            False, True, use_tile, -1, -1, 0.5, "", False]


class Script:
    def __init__(self, title, args_from=0, args_to=0, filename="x.py"):
        self._title = title
        self.args_from, self.args_to = args_from, args_to
        self.filename = filename

    def title(self):
        return self._title


class Runner:
    def __init__(self, scripts):
        self.alwayson_scripts = scripts


class FakeP:
    def __init__(self, prompt, n=1, hr=True, cargs=None, installed=True, n_iter=1, enable_hr=False):
        self.prompt = prompt
        self.negative_prompt = NEG
        self.n_iter, self.batch_size, self.iteration = n_iter, n, 0
        self.enable_hr = enable_hr
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [NEG] * n
        if hr:
            self.all_hr_prompts = [prompt] * n
            self.all_hr_negative_prompts = [NEG] * n
        self.own = (7, True, True)  # PromptBlocks' own args come first here
        cargs = couple_args() if cargs is None else cargs
        scripts = [Script("PromptBlocks", 0, 3)]
        if installed:
            scripts.append(Script("Forge Couple", 3, 3 + len(cargs), "C:/x/scripts/forge_couple.py"))
        self.scripts = Runner(scripts)
        self.script_args = tuple(self.own) + tuple(cargs)  # WebUI: a tuple (txt2img.py)


def run(p, seed=7, blocks=BLOCKS, couple_enabled=True, add_ad=True, keep=False, hook=False):
    logs = []
    generate.process(p, "txt2img", (seed, add_ad, keep), lambda: copy.deepcopy(blocks),
                     hook_ready=lambda: hook, log=logs.append, couple_enabled=couple_enabled)
    return logs


def strip_couple(blocks):
    return {n: {k: v for k, v in b.items() if k != "couple"} for n, b in blocks.items()}


def snapshot(p):
    return (copy.deepcopy(state.last_picks), copy.deepcopy(state.last_generated),
            copy.deepcopy(p.extra_generation_params), list(p.all_prompts), list(p.all_negative_prompts),
            list(getattr(p, "all_hr_prompts", []) or []), list(getattr(p, "all_hr_negative_prompts", []) or []),
            copy.deepcopy(getattr(p, adetailer.P_ATTR, None)), copy.deepcopy(getattr(p, adetailer.REGIONS_ATTR, None)),
            p.script_args, getattr(p, generate.COUPLE_ARGS_ATTR, None))


def lines(prompt, seed, background="first", blocks=BLOCKS):
    return expansion.expand_positive(prompt, blocks, seed, couple={"separator": "\n", "background": background})


def couple_slice(p):
    return list(p.script_args[3:])


# ------------------------------------------------------------------ Leave: identical to today

@pytest.mark.parametrize("setup", [
    dict(couple_enabled=False, cargs=couple_args()),                        # integration off, panel off
    dict(couple_enabled=False, cargs=couple_args(enable=True)),             # integration off, panel on
    dict(couple_enabled=True, installed=False),                             # Couple not installed
])
@pytest.mark.parametrize("prompt", ["masterpiece, ~Duo", "masterpiece, ~Solo, %PEmo", "a\n~Duo"])
def test_integration_off_or_not_installed_identical_to_blocks_without_setting(setup, prompt):
    setup = dict(setup)
    enabled = setup.pop("couple_enabled")
    results = []
    for blocks in (BLOCKS, strip_couple(BLOCKS)):
        state.warned.clear()
        p = FakeP(prompt, n=2, **setup)
        before = p.script_args
        logs = run(p, blocks=blocks, couple_enabled=enabled)
        assert p.script_args is before
        assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params
        results.append((snapshot(p)[:9], logs))
    assert results[0] == results[1]


@pytest.mark.parametrize("cargs", [couple_args(), couple_args(enable=True),
                                   couple_args(enable=True, background="First Line")])
def test_no_block_with_setting_identical_to_today(cargs):
    prompt = "masterpiece, ~Plain, %PEmo\n~Alice"
    p = FakeP(prompt, n=2, cargs=cargs)
    before = p.script_args
    logs = run(p, blocks=strip_couple(BLOCKS))
    # Same as a run where the switch cannot exist (integration path of section 52 alone).
    reading = couple.parse_args(cargs)
    regs = picks.regions_of(reading.settings)
    seeds = [7, 8]
    want = [picks.expand_one(prompt, strip_couple(BLOCKS), s, regs).text for s in seeds]
    assert p.all_prompts == want == p.all_hr_prompts
    assert p.script_args is before and getattr(p, generate.COUPLE_ARGS_ATTR, None) is None
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params
    assert logs == []
    assert generate.restore_couple_args(p) is False and p.script_args is before


# ------------------------------------------------------------------ panel off + used On block

def test_panel_off_on_block_switches_couple_on():
    prompt = "masterpiece, ~Duo"
    p = FakeP(prompt, n=2)
    original = p.script_args
    logs = run(p)
    # New tuple, right values; PromptBlocks' own args are the same objects.
    assert isinstance(p.script_args, tuple) and p.script_args is not original
    assert p.script_args[:3] == original[:3]
    want = list(original[3:])
    want[0], want[2], want[4], want[5], want[6] = True, "Basic", "Horizontal", "First Line", 0.5
    assert couple_slice(p) == want
    # Prompts expanded as Couple lines with the decided settings; hires list equals the main pass.
    expected = [lines(prompt, s).text for s in (7, 8)]
    assert p.all_prompts == expected == p.all_hr_prompts
    assert p.all_prompts[0] == "masterpiece, 2girls\nalice\nbella"
    # Infotext: the switch key and the regions key of the decided settings.
    assert p.extra_generation_params[generate.COUPLE_INFOTEXT_KEY] == ON_SUMMARY
    assert p.extra_generation_params[generate.REGIONS_INFOTEXT_KEY] == "basic horizontal, background first"
    assert logs == []
    # Restore in postprocess: the original tuple object comes back, once.
    assert getattr(p, generate.COUPLE_ARGS_ATTR) is original
    assert generate.restore_couple_args(p) is True
    assert p.script_args is original
    assert generate.restore_couple_args(p) is False


def test_switch_on_equals_manual_couple_on():
    # Everything downstream (prompts, picks for Pin, ADetailer [SEP] plans, regions infotext) is what a
    # manually enabled Couple with the same settings gives.
    prompt = "masterpiece, ~Duo, %PEmo"
    auto = FakeP(prompt, n=2)
    run(auto, add_ad=True, hook=True)
    auto_picks = copy.deepcopy(state.last_picks)
    manual = FakeP(prompt, n=2, cargs=couple_args(enable=True, background="First Line"))
    run(manual, add_ad=True, hook=True)
    assert auto.all_prompts == manual.all_prompts and auto.all_hr_prompts == manual.all_hr_prompts
    assert auto_picks == state.last_picks
    plans = getattr(auto, adetailer.REGIONS_ATTR, None)
    assert plans and repr(plans) == repr(getattr(manual, adetailer.REGIONS_ATTR, None))
    a = dict(auto.extra_generation_params)
    assert a.pop(generate.COUPLE_INFOTEXT_KEY) == ON_SUMMARY
    m = dict(manual.extra_generation_params)
    assert generate.COUPLE_INFOTEXT_KEY not in m
    assert {k: (v.values if isinstance(v, generate.ImageInfotext) else v) for k, v in a.items()} == \
           {k: (v.values if isinstance(v, generate.ImageInfotext) else v) for k, v in m.items()}
    assert getattr(manual, generate.COUPLE_ARGS_ATTR, None) is None


def test_adetailer_sep_plan_follows_decided_direction(monkeypatch):
    monkeypatch.setattr(adetailer, "face_tab_enabled", lambda p: True)  # an ADetailer face tab is on
    vertical = copy.deepcopy(BLOCKS)
    vertical["Duo"]["couple"] = dict(ON_FIRST, direction="vertical")
    p = FakeP("masterpiece, ~Duo")
    logs = run(p, blocks=vertical, add_ad=True, hook=True)
    assert p.script_args[3 + 4] == "Vertical"
    assert getattr(p, adetailer.REGIONS_ATTR, None) is None  # Vertical: no per-face routing
    # Couple warnings read the EFFECTIVE settings (Vertical), not the panel (off).
    assert "[PromptBlocks] " + couple.WARN_VERTICAL in logs
    p = FakeP("masterpiece, ~Duo")
    run(p, add_ad=True, hook=True)
    assert getattr(p, adetailer.REGIONS_ATTR, None)


def test_pin_picks_come_from_final_pass():
    prompt = "masterpiece, %PPose"
    for seed in range(40):
        if lines(prompt, seed).picks and lines(prompt, seed).picks[0]["block"] == "Duo":
            break
    else:
        pytest.skip("no seed picks Duo")
    p = FakeP(prompt)
    run(p, seed=seed)
    assert p.extra_generation_params[generate.COUPLE_INFOTEXT_KEY] == ON_SUMMARY
    assert state.last_picks["txt2img"] == lines(prompt, seed).picks


# ------------------------------------------------------------------ panel on + used Off block

def test_panel_on_off_block_switches_couple_off():
    prompt = "masterpiece, ~Solo"
    p = FakeP(prompt, n=2, cargs=couple_args(enable=True))
    # A reused p (Loopback) still carries Forge Couple's keys of an earlier run.
    p.extra_generation_params.update({"forge_couple": True, "forge_couple_mode": "Basic", "Other": 1})
    original = p.script_args
    logs = run(p)
    want = list(original[3:])
    want[0] = False
    assert couple_slice(p) == want and isinstance(p.script_args, tuple)
    assert not any(k.startswith("forge_couple") for k in p.extra_generation_params)
    assert p.extra_generation_params["Other"] == 1
    # Single-scope expansion: the block's new line stays text.
    expected = [expansion.expand_positive(prompt, BLOCKS, s).text for s in (7, 8)]
    assert p.all_prompts == expected == p.all_hr_prompts
    assert p.all_prompts[0] == "masterpiece, 1girl\nstanding"
    assert p.extra_generation_params[generate.COUPLE_INFOTEXT_KEY] == "off by ~Solo"
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params
    assert logs == []
    assert generate.restore_couple_args(p) and p.script_args is original


def test_panel_off_off_block_does_nothing():
    p = FakeP("masterpiece, ~Solo")
    original = p.script_args
    logs = run(p)
    assert p.script_args is original and logs == []
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params


# ------------------------------------------------------------------ ignored cases

def test_multi_line_template_untouched_with_note():
    prompt = "masterpiece\n~Duo"
    p = FakeP(prompt)
    original = p.script_args
    logs = run(p)
    assert p.script_args is original
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params
    assert "[PromptBlocks] " + couple_switch.NOTE_TEMPLATE_LINES.format(pieces=2) in logs
    assert p.all_prompts == [expansion.expand_positive(prompt, BLOCKS, 7).text]


def test_tile_mode_untouched_with_note():
    p = FakeP("masterpiece, ~Duo", cargs=couple_args(use_tile=True))
    original = p.script_args
    logs = run(p)
    assert p.script_args is original
    assert "[PromptBlocks] " + couple_switch.NOTE_TILE in logs
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params


def test_too_few_lines_not_switched_on_with_warning():
    prompt = "masterpiece, ~Lonely"
    p = FakeP(prompt)
    original = p.script_args
    logs = run(p)
    assert p.script_args is original and getattr(p, generate.COUPLE_ARGS_ATTR, None) is None
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params
    assert "[PromptBlocks] " + couple_switch.WARN_LINES.format(block="Lonely", count=1, needed=2) in logs
    assert p.all_prompts == p.all_hr_prompts == [expansion.expand_positive(prompt, BLOCKS, 7).text]


def test_advanced_mode_panel_kept_with_note():
    p = FakeP("masterpiece, ~Duo", cargs=couple_args(enable=True, mode="Advanced"))
    original = p.script_args
    logs = run(p)
    assert p.script_args is original
    assert "[PromptBlocks] " + couple_switch.NOTE_MODE.format(mode="Advanced", block="Duo") in logs


# ------------------------------------------------------------------ E1: one decision per Generate

def _batch_seed(prompt, first, other):
    for base in range(300):
        names = [lines(prompt, base + i).picks[0]["block"] for i in range(3)]
        if names[0] == first and other in names[1:]:
            return base, names
    pytest.skip("no seed found")


def test_batch_one_decision_from_image_1_with_warning():
    prompt = "masterpiece, %PPose"
    base, names = _batch_seed(prompt, "Duo", "Plain")
    p = FakeP(prompt, n=3)
    logs = run(p, seed=base)
    assert p.script_args[3] is True  # one decision: image 1's On
    assert p.extra_generation_params[generate.COUPLE_INFOTEXT_KEY] == ON_SUMMARY
    differ = ", ".join(str(i + 1) for i, n in enumerate(names) if i and n != "Duo")
    assert "[PromptBlocks] " + couple_switch.WARN_IMAGES.format(images=differ) in logs
    # Every image is expanded with the ONE decided setting.
    assert p.all_prompts == [lines(prompt, base + i).text for i in range(3)] == p.all_hr_prompts


def test_batch_image_1_leave_decides_leave_with_warning():
    prompt = "masterpiece, %PPose"
    base, names = _batch_seed(prompt, "Plain", "Duo")
    p = FakeP(prompt, n=3)
    original = p.script_args
    logs = run(p, seed=base)
    assert p.script_args is original
    differ = ", ".join(str(i + 1) for i, n in enumerate(names) if i and n != "Plain")
    assert "[PromptBlocks] " + couple_switch.WARN_IMAGES.format(images=differ) in logs
    assert p.all_prompts == [expansion.expand_positive(prompt, BLOCKS, base + i).text for i in range(3)]


# ------------------------------------------------------------------ hires / batch count warning

@pytest.mark.parametrize("compat,enable_hr,n_iter,warn", [
    (True, True, 2, True), (False, True, 2, False), (True, False, 2, False), (True, True, 1, False)])
def test_hires_batch_count_compatibility_warning(compat, enable_hr, n_iter, warn):
    p = FakeP("masterpiece, ~Duo", cargs=couple_args(disable_hr=compat), n_iter=n_iter, enable_hr=enable_hr)
    logs = run(p)
    assert p.script_args[3] is True
    assert (("[PromptBlocks] " + couple_switch.WARN_HIRES_BATCH) in logs) is warn


# ------------------------------------------------------------------ re-run guard / reuse of p

def test_adetailer_rerun_on_copy_does_not_switch_again():
    p = FakeP("masterpiece, ~Duo")
    original = p.script_args
    run(p)
    switched = p.script_args
    c = copy.copy(p)
    snap = snapshot(c)
    run(c)
    assert snapshot(c) == snap and c.script_args is switched
    assert getattr(p, generate.COUPLE_ARGS_ATTR) is original


def test_reused_p_reads_the_users_panel_again():
    # Loopback / img2img batch folder: process_images() again on the same p with fresh template prompts.
    p = FakeP("masterpiece, ~Duo")
    original = p.script_args
    run(p)
    generate.restore_couple_args(p)  # postprocess
    p.all_prompts = ["masterpiece, ~Plain"]
    p.all_hr_prompts = ["masterpiece, ~Plain"]
    run(p)
    assert p.script_args is original
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params


def test_stale_switch_restored_at_next_process():
    # A run that never reached postprocess (interrupt) must not leave its args for the next panel reading.
    p = FakeP("masterpiece, ~Duo")
    original = p.script_args
    run(p)
    p.all_prompts = ["masterpiece, ~Plain"]
    p.all_hr_prompts = ["masterpiece, ~Plain"]
    run(p)
    assert p.script_args is original and getattr(p, generate.COUPLE_ARGS_ATTR, None) is None


def test_couple_infotext_key_cleaned_on_rerun():
    p = FakeP("masterpiece, ~Duo")
    run(p)
    assert generate.COUPLE_INFOTEXT_KEY in p.extra_generation_params
    generate.restore_couple_args(p)
    p.all_prompts = ["masterpiece, ~Alice"]
    p.all_hr_prompts = ["masterpiece, ~Alice"]
    run(p)
    assert generate.COUPLE_INFOTEXT_KEY not in p.extra_generation_params


# ------------------------------------------------------------------ preview: same decision and line

def payload(**kw):
    base = {"enable": False, "compatibility": True, "mode": "Basic", "separator": "", "direction": "Horizontal",
            "background": "None", "background_weight": 0.5, "use_tile": False, "common_parser": "{ }"}
    base.update(kw)
    return base


def pv(prompt, seed, pl, blocks=BLOCKS, **kw):
    kw.setdefault("couple_enabled", True)
    return preview.preview_response(prompt, seed, load=lambda: copy.deepcopy(blocks), couple_payload=pl, **kw)


@pytest.mark.parametrize("seed", [0, 7, 31])
def test_preview_same_decision_and_line_as_generate(seed):
    prompt = "masterpiece, ~Duo, %PEmo"
    p = FakeP(prompt)
    run(p, seed=seed)
    body = pv(prompt, seed, payload())
    assert body["couple_switch"] == couple_switch.PREVIEW_PREFIX + ON_SUMMARY
    assert body["couple_switch"] == "\U0001f500 Forge Couple: " + p.extra_generation_params[generate.COUPLE_INFOTEXT_KEY]
    assert body["text"] == p.all_prompts[0]
    assert [r["label"] for r in body["regions"]] == ["Background", "Region 1", "Region 2"]
    assert "notes" not in body


def test_preview_off_line_and_single_text():
    prompt = "masterpiece, ~Solo"
    p = FakeP(prompt, cargs=couple_args(enable=True))
    run(p, seed=3)
    body = pv(prompt, 3, payload(enable=True))
    assert body["couple_switch"] == couple_switch.PREVIEW_PREFIX + "off by ~Solo"
    assert "regions" not in body and body["text"] == p.all_prompts[0] == "masterpiece, 1girl\nstanding"


def test_preview_missing_weight_defaults_to_half():
    pl = payload()
    del pl["background_weight"]
    assert pv("masterpiece, ~Duo", 1, pl)["couple_switch"] == couple_switch.PREVIEW_PREFIX + ON_SUMMARY


def test_preview_notes_and_no_line_when_ignored():
    body = pv("masterpiece\n~Duo", 1, payload())
    assert "couple_switch" not in body
    assert couple_switch.NOTE_TEMPLATE_LINES.format(pieces=2) in body["notes"]
    body = pv("masterpiece, ~Lonely", 1, payload())
    assert "couple_switch" not in body and "regions" not in body
    assert couple_switch.WARN_LINES.format(block="Lonely", count=1, needed=2) in body["notes"]
    body = pv("masterpiece, ~Duo", 1, payload(), couple_enabled=False)
    assert "couple_switch" not in body and "regions" not in body
    assert couple_switch.NOTE_INTEGRATION_OFF in body["notes"]


def test_preview_warnings_use_effective_reading():
    vertical = copy.deepcopy(BLOCKS)
    vertical["Duo"]["couple"] = dict(ON_FIRST, direction="vertical")
    ad = {"enable": True, "tab_enable": True, "model": "face_yolov8n.pt", "prompt": ""}
    body = pv("masterpiece, ~Duo", 1, payload(), blocks=vertical, ad_payload=ad)
    assert body["couple_switch"].endswith("(Vertical, First Line, 0.5)")
    assert couple.WARN_VERTICAL in body["notes"] and "ad_parts" not in body
    # A DISABLED Advanced panel is switched on in Basic: no WARN_MODE (the panel's mode is not what runs).
    body = pv("masterpiece, ~Duo", 1, payload(mode="Advanced"), ad_payload=ad)
    assert body["couple_switch"] == couple_switch.PREVIEW_PREFIX + ON_SUMMARY
    assert "notes" not in body
    assert [x["label"] for x in body["ad_parts"]] == ["ADetailer face 1", "ADetailer face 2"]


def test_preview_without_block_setting_unchanged():
    prompt = "masterpiece, ~Plain\n~Alice"
    for pl in (payload(), payload(enable=True)):
        a = pv(prompt, 5, pl)
        b = pv(prompt, 5, pl, blocks=strip_couple(BLOCKS))
        assert a == b and "couple_switch" not in a


def test_panel_from_payload_matches_parse_panel_args():
    got = couple_switch.panel_from_payload(payload(enable=True, separator="\\n", background="Last Line",
                                                   background_weight=0.3)).panel
    want = couple.parse_panel_args(couple_args(enable=True, separator="\\n", background="Last Line",
                                               weight=0.3)).panel
    assert got == want
    assert couple_switch.panel_from_payload(None).panel is None
    assert couple_switch.panel_from_payload({"enable": "x"}).panel is None
