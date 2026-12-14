"""Section 52 step B: Settings (Forge Couple / ADetailer integration) and reading Forge Couple's args
(pb_core/couple.py, generate.process(adetailer_enabled=, couple_enabled=))."""
import copy

import pytest

from pb_core import adetailer, couple, expansion, generate, state, storage

BLOCKS = {
    "Alice": {"category": "PChar", "text": "alice", "lora": "<lora:alice:0.8>",
              "adetailer": ["blue eyes", "", "", ""],
              "subs": [{"name": "armor", "text": "ARMOR", "mode": "exclude", "slot": "Outfit"},
                       {"name": "dress", "text": "ALICE_DRESS", "mode": "include", "slot": "Outfit"}]},
    "Bella": {"category": "PChar", "text": "bella",
              "subs": [{"name": "outfit", "text": "BELLA_DRESS", "mode": "include", "slot": "Outfit"}]},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
}
PROMPT = "~Alice.armor, %PEmo\n~Bella, %PEmo"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": False, "img2img": False})


def couple_args(enable=True, disable_hr=True, mode="Basic", separator="", direction="Horizontal",
                background="None", use_tile=None):
    # Forge Couple 7.1.0 ui() order: 11 components + 6 tile args (gr.State(None) in txt2img).
    return [enable, disable_hr, mode, separator, direction, background, 0.5, [[0, 0.5, 0, 1, 1]], "{ }",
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
    def __init__(self, prompt=PROMPT, n=3, hr=True, cargs=None, installed=True):
        self.prompt = prompt
        self.negative_prompt = "lowres, %PEmo"
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [self.negative_prompt] * n
        if hr:
            self.all_hr_prompts = [prompt] * n
            self.all_hr_negative_prompts = [self.negative_prompt] * n
        own = [7, True, True]  # PromptBlocks' own args come first here
        cargs = couple_args() if cargs is None else cargs
        scripts = [Script("PromptBlocks", 0, 3)]
        if installed:
            scripts.append(Script("Forge Couple", 3, 3 + len(cargs), "C:/x/scripts/forge_couple.py"))
        self.scripts = Runner(scripts)
        self.script_args = own + list(cargs)


def run(p, seed=7, couple_enabled=True, adetailer_enabled=True, add_ad=True, keep=True, hook=True):
    calls, logs, debugs = [], [], []
    generate.process(p, "txt2img", (seed, add_ad, keep), lambda: copy.deepcopy(BLOCKS),
                     hook_ready=lambda: calls.append(1) or hook, log=logs.append,
                     debug=lambda *a: debugs.append(a), adetailer_enabled=adetailer_enabled,
                     couple_enabled=couple_enabled)
    return calls, logs, debugs


def snapshot(p):
    return (copy.deepcopy(state.last_picks), copy.deepcopy(state.last_generated),
            copy.deepcopy(p.extra_generation_params), list(p.all_prompts), list(p.all_negative_prompts),
            list(getattr(p, "all_hr_prompts", []) or []), list(getattr(p, "all_hr_negative_prompts", []) or []),
            copy.deepcopy(getattr(p, adetailer.P_ATTR, None)))


def expected_regions(prompt, seeds, background=None, separator="\n"):
    # Section 54 step 3c: Generate's Couple path is engine v2 lines (expansion.expand_positive(couple=...)).
    couple_settings = {"separator": separator, "background": background}
    return [expansion.expand_positive(prompt, BLOCKS, s, couple=couple_settings).text for s in seeds]


# ------------------------------------------------------------------------------------- separator rule

@pytest.mark.parametrize("text,expected", [
    ("", "\n"), ("   ", "\n"), ("\\n", "\n"), ("\\t", "\n"),  # "\t" -> " " -> blank -> newline
    ("|", "|"), (" | ", " | "), ("a\\tb", "a b"), ("\\n\\n", "\n"), ("x\\n\\ny", "x\n\ny"), ("x\\ny", "x\ny"), ("BREAK", "BREAK"),
])
def test_separator_matches_couple_rule(text, expected):
    assert couple.couple_separator(text) == expected
    # Oracle: Forge Couple's own lines (scripts/forge_couple.py, after_extra_networks_activate).
    separator = text.replace("\\n", "\n").replace("\\t", " ")
    if not separator.strip():
        separator = "\n"
    assert couple.couple_separator(text) == separator


# ------------------------------------------------------------------------------------- parse_args

def test_basic_mode_returns_settings():
    r = couple.parse_args(couple_args(background="First Line", direction="Vertical", separator="|",
                                      disable_hr=False))
    assert r.settings == {"separator": "|", "background": "first", "direction": "vertical", "mode": "basic",
                          "hires": True, "common_parser": "{ }"}
    assert r.reason is None
    r = couple.parse_args(couple_args(background="Last Line"))
    assert r.settings["background"] == "last" and r.settings["separator"] == "\n"
    assert r.settings["direction"] == "horizontal" and r.settings["hires"] is False
    assert couple.parse_args(couple_args()).settings["background"] is None


def test_dict_input():
    r = couple.parse_args({"enable": True, "disable_hr": True, "mode": "Basic", "separator": "",
                           "direction": "Horizontal", "background": "First Line"})
    assert r.settings["background"] == "first"
    assert couple.parse_args({"enable": True}).settings is None  # missing keys -> not readable
    assert couple.parse_args({"enable": True}).warn


@pytest.mark.parametrize("args,warn", [
    (couple_args(enable=False), False),
    (couple_args(mode="Advanced"), False),
    (couple_args(mode="Mask"), False),
    (couple_args(use_tile=True), False),
    (couple_args(mode="Weird"), True),
    (couple_args(enable="yes"), True),
    (couple_args(disable_hr=None), True),
    (couple_args(separator=None), True),
    (couple_args(direction="Diagonal"), True),
    (couple_args(background="Middle Line"), True),
    (couple_args()[:11], True),  # wrong arg count
    (couple_args() + [None], True),
    (None, True),
    ("Basic", True),
])
def test_not_applicable_gives_reason(args, warn):
    r = couple.parse_args(args)
    assert r.settings is None
    assert isinstance(r.reason, str) and r.reason
    assert r.warn is warn
    assert r.reason.isascii()


def test_disabled_ignores_other_values():
    assert couple.parse_args(couple_args(enable=False, mode="???")).warn is False


# ------------------------------------------------------------------------------------- read(p)

def test_read_finds_script_by_title_and_slices_args():
    p = FakeP(cargs=couple_args(background="Last Line"))
    assert couple.read(p).settings["background"] == "last"


def test_read_finds_script_by_filename():
    p = FakeP()
    p.scripts.alwayson_scripts[1]._title = "Forge Couple v9"
    assert couple.read(p).settings is not None
    p.scripts.alwayson_scripts[1].filename = "C:\\x\\scripts\\other.py"
    assert couple.read(p) == couple.NOT_INSTALLED


def test_read_not_installed_is_silent():
    assert couple.read(FakeP(installed=False)) == couple.NOT_INSTALLED
    p = FakeP()
    p.scripts = None
    assert couple.read(p) == couple.NOT_INSTALLED
    p = FakeP()
    del p.scripts
    assert couple.read(p) == couple.NOT_INSTALLED


def test_read_broken_ranges_warn():
    p = FakeP()
    p.scripts.alwayson_scripts[1].args_to = 999
    assert couple.read(p).warn
    p = FakeP()
    p.scripts.alwayson_scripts[1].args_from = None
    assert couple.read(p).warn
    p = FakeP()
    p.script_args = None
    assert couple.read(p).warn
    p = FakeP()
    p.scripts.alwayson_scripts[1].args_to -= 1  # one arg short
    assert couple.read(p).warn


def test_broken_title_does_not_raise():
    class Bad(Script):
        def title(self):
            raise RuntimeError("x")
    p = FakeP()
    p.scripts.alwayson_scripts.insert(0, Bad("", filename=None))
    assert couple.read(p).settings is not None


def test_infotext_value():
    assert couple.infotext({"mode": "basic", "direction": "horizontal", "background": "first"}) \
        == "basic horizontal, background first"
    assert couple.infotext({"mode": "basic", "direction": "vertical", "background": None}) \
        == "basic vertical, background none"


# ------------------------------------------------------------------------------------- generate.process

def test_regions_used_for_positive_and_negatives_unchanged():
    p = FakeP(hr=False)
    _, logs, _ = run(p)
    assert p.all_prompts == expected_regions(PROMPT, [7, 8, 9])
    assert all(x.startswith("ARMOR, ") and "BELLA_DRESS" in x for x in p.all_prompts)
    assert p.all_negative_prompts == generate.expand_list([p.negative_prompt] * 3, [7, 8, 9], BLOCKS, lora=False)
    assert p.extra_generation_params[generate.REGIONS_INFOTEXT_KEY] == "basic horizontal, background none"
    assert logs == []


def test_hires_uses_regions_when_couple_active_in_hires():
    # Section 54.6 (step 3c): with a background line Couple needs 3 lines, so the background line is added
    # here (the 2-line PROMPT is below Couple's own threshold, see the next test).
    prompt = "best\n" + PROMPT
    p = FakeP(prompt=prompt, cargs=couple_args(disable_hr=False, background="First Line"))
    run(p)
    assert p.all_prompts == expected_regions(prompt, [7, 8, 9], background="first")
    assert p.all_hr_prompts == p.all_prompts  # same seeds -> hires picks match the main pass
    assert p.extra_generation_params[generate.REGIONS_INFOTEXT_KEY] == "basic horizontal, background first"


def test_fewer_lines_than_couple_needs_is_one_scope():
    # Forge Couple switches itself off with fewer than 3 lines (2 without a background line), design notes
    # 54.6: PromptBlocks mirrors it -> one scope, no regions key.
    p = FakeP(cargs=couple_args(background="First Line"))
    run(p)
    assert p.all_prompts == [expansion.expand_positive(PROMPT, BLOCKS, s).text for s in (7, 8, 9)]
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params


@pytest.mark.parametrize("disable_hr", [True, False])
def test_hires_picks_match_main_pass_with_compatibility_on_and_off(disable_hr):
    prompt = "~Alice.armor\n~Bella"
    p = FakeP(prompt=prompt, cargs=couple_args(disable_hr=disable_hr))
    run(p)
    assert p.all_prompts == expected_regions(prompt, [7, 8, 9])
    assert p.all_hr_prompts == p.all_prompts
    # Bella keeps her outfit in both lists (prompt-wide, ~Alice.armor would remove it).
    assert all(x.split("\n")[1].startswith("bella, BELLA_DRESS") for x in p.all_prompts + p.all_hr_prompts)
    assert p.all_hr_negative_prompts == p.all_negative_prompts


def test_custom_separator():
    prompt = "~Alice.armor | ~Bella"
    p = FakeP(prompt=prompt, hr=False, cargs=couple_args(separator=" | "))
    run(p)
    assert p.all_prompts == expected_regions(prompt, [7, 8, 9], separator=" | ")
    assert "BELLA_DRESS" in p.all_prompts[0]


def test_regions_key_only_with_regions():
    p = FakeP(prompt="~Alice, %PEmo", hr=False)
    run(p)
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params
    assert generate.TEMPLATE_INFOTEXT_KEY in p.extra_generation_params


def test_regions_key_removed_on_rerun_without_regions():
    p = FakeP(hr=False)
    run(p)
    assert generate.REGIONS_INFOTEXT_KEY in p.extra_generation_params
    p.all_prompts = [PROMPT] * 3  # Loopback-like re-run on the same p, Couple integration now off
    p.all_negative_prompts = [p.negative_prompt] * 3
    run(p, couple_enabled=False)
    assert generate.REGIONS_INFOTEXT_KEY not in p.extra_generation_params


def baseline(hr=True, **kw):
    p = FakeP(hr=hr, installed=False)
    run(p, couple_enabled=False, **kw)
    return snapshot(p)


@pytest.mark.parametrize("make", [
    lambda: (FakeP(), False),                                       # setting off
    lambda: (FakeP(installed=False), True),                         # Couple not installed
    lambda: (FakeP(cargs=couple_args(enable=False)), True),         # Couple disabled
    lambda: (FakeP(cargs=couple_args(mode="Advanced")), True),
    lambda: (FakeP(cargs=couple_args(mode="Mask")), True),
    lambda: (FakeP(cargs=couple_args(use_tile=True)), True),
    lambda: (FakeP(cargs=couple_args(direction="???")), True),      # unexpected value
    lambda: (FakeP(cargs=couple_args()[:5]), True),                 # wrong arg count
])
def test_without_regions_identical_to_today(make):
    p, enabled = make()
    run(p, couple_enabled=enabled)
    assert snapshot(p) == baseline()


def test_one_console_line_only_for_problems():
    _, logs, _ = run(FakeP(installed=False))
    assert logs == []
    _, logs, debugs = run(FakeP(cargs=couple_args(mode="Advanced")))
    # Section 52 step D: Advanced mode now gives its one (once per session) warning line.
    assert logs == ["[PromptBlocks] " + couple.WARN_MODE.format(mode="Advanced")]
    assert any("Advanced" in str(d) for d in debugs)
    _, logs, _ = run(FakeP(cargs=couple_args(mode="Advanced")))
    assert logs == []
    _, logs, _ = run(FakeP(cargs=couple_args(background="??")))
    assert len(logs) == 1 and "Forge Couple integration off" in logs[0] and logs[0].isascii()
    _, logs, _ = run(FakeP(cargs=couple_args(background="??")), couple_enabled=False)
    assert logs == []


def test_rerun_guard_does_not_read_couple_again():
    p = FakeP(cargs=couple_args(background="??"))
    _, logs, _ = run(p)
    assert len(logs) == 1
    _, logs, _ = run(p)  # ADetailer's re-run on copy(p): skipped entirely
    assert logs == []


def test_regions_keep_adetailer_additions():
    p = FakeP(hr=False)
    run(p)
    table = getattr(p, adetailer.P_ATTR)
    assert table and all(row[0] == [("Alice", "blue eyes")] for row in table)


# ------------------------------------------------------------------------------------- ADetailer setting

def test_adetailer_off_installs_no_hook_and_adds_nothing():
    p = FakeP(installed=False)
    calls, _, _ = run(p, couple_enabled=False, adetailer_enabled=False)
    assert calls == []  # hook_ready() never called -> no hook installed
    assert getattr(p, adetailer.P_ATTR) is None
    assert getattr(p, adetailer.LORA_SYNC_ATTR) is None
    assert getattr(p, adetailer.APPLIED_ATTR) is None
    assert generate.ADETAILER_INFOTEXT_KEY not in p.extra_generation_params
    assert generate.LORA_SYNC_INFOTEXT_KEY not in p.extra_generation_params


def test_adetailer_off_same_prompts_as_with_checkboxes_off():
    p = FakeP(installed=False)
    run(p, couple_enabled=False, adetailer_enabled=False)
    assert snapshot(p) == baseline(add_ad=False, keep=False)


def test_adetailer_on_is_default_and_unchanged():
    p = FakeP(installed=False)
    calls = []
    generate.process(p, "txt2img", (7, True, True), lambda: copy.deepcopy(BLOCKS),
                     hook_ready=lambda: calls.append(1) or True, log=lambda *a: None)
    assert calls == [1]
    assert getattr(p, adetailer.P_ATTR)
    assert isinstance(getattr(p, adetailer.LORA_SYNC_ATTR), adetailer.LoraSync)


def test_adetailer_off_with_cycle_or_no_blocks_still_no_hook():
    p = FakeP(installed=False)
    calls = []
    generate.process(p, "txt2img", (7, True, True), lambda: {}, hook_ready=lambda: calls.append(1) or True,
                     log=lambda *a: None, adetailer_enabled=False)
    assert calls == []
