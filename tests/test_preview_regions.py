"""Section 53: the accordion preview (POST /promptblocks/preview, pb_core/preview.py) shows Forge Couple
regions and per-face ADetailer texts; without the "couple" payload the body is the pre-section-53 one."""
import json

import pytest

from pb_core import (adetailer, bans, chance, couple, expansion, parser, picks, preview, regions, storage,
                     subrows)

BLOCKS = {
    "Alice": {"category": "PChar", "text": "1girl, alice, blonde hair", "lora": "<lora:alice:0.8>",
              "adetailer": ["blue eyes", "", "alice hands", ""],
              "subs": [{"name": "armor", "text": "armor", "mode": "include", "slot": "Outfit"}]},
    "Bella": {"category": "PChar", "text": "1girl, bella, red hair", "adetailer": ["green eyes", "", "", ""],
              "subs": [{"name": "dress", "text": "red dress", "mode": "include", "slot": "Outfit"}]},
    "Light": {"category": "PBg", "text": "forest", "adetailer": ["soft light", "", "", ""]},
    "Snow": {"category": "PBg", "text": "snowfield", "slot": "Outfit"},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
}
H_BG_FIRST = "masterpiece, 2girls, ~Light\n2girls, ~Alice\n2girls, ~Bella"
SEED = 7


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    # Tests never touch the real data folder (blocks come from `load`, but keep storage away anyway).
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def load(blocks=BLOCKS):
    return lambda: json.loads(json.dumps(blocks))


def couple_payload(enable=True, mode="Basic", separator="", direction="Horizontal", background="First Line",
                   **extra):
    return {"enable": enable, "compatibility": True, "mode": mode, "separator": separator,
            "direction": direction, "background": background, **extra}


def ad_payload(prompt="", model="face_yolov8n.pt", enable=True, tab_enable=True):
    return {"enable": enable, "tab_enable": tab_enable, "model": model, "prompt": prompt}


def run(prompt, seed=SEED, blocks=BLOCKS, **kw):
    kw.setdefault("couple_enabled", True)
    return preview.preview_response(prompt, seed, load=load(blocks), **kw)


def legacy_body(prompt, seed, blocks):
    """The route body before section 53 (scripts/promptblocks.py) as the reference, retargeted in section 54
    step 3b to engine v2: one expansion.expand_positive of the whole prompt, "occupied_slots" from its
    occupied map (54.11 R7), ADetailer additions inheriting that map."""
    from_field = seed is not None and seed >= 0
    seed = seed if from_field else 123456
    try:
        r = expansion.expand_positive(prompt, blocks, seed)
    except parser.BlockCycleError as e:
        return {"error": str(e)}
    text, trace, uses, ban_events, chance_events = r.text, r.trace, r.uses, r.ban_events, r.chance_events
    unknown, all_inactive = parser.preview_warnings(text, blocks)
    ad_errors, ad_ban_events = [], []
    additions = adetailer.image_additions(blocks, uses, seed, ad_errors, ban_events=ad_ban_events,
                                          occupied=r.occupied)
    unknown, all_inactive = adetailer.preview_warnings(additions, blocks, unknown, all_inactive)
    return {
        "text": text,
        "seed": seed,
        "from_field": from_field,
        "unknown": unknown,
        "all_inactive": all_inactive,
        "subs_picked": subrows.api_trace(trace),
        "occupied_slots": sorted(slot for slot, who in r.occupied.items() if who),
        "chance": chance.chance_lines(chance_events),
        "adetailer": {"tabs": adetailer.preview_entries(additions), "errors": ad_errors},
        "bans": bans.ban_lines(ban_events) + adetailer.preview_ban_lines(ad_ban_events),
    }


def dumps(body):
    return json.dumps(body, ensure_ascii=False, sort_keys=False)


LEGACY_PROMPTS = [
    H_BG_FIRST, "~Alice, %PEmo, ~Nope", "%PBg?50, ~Alice.armor, ~Bella", "", "~Alice*Outfit\n%PChar",
]


# ------------------------------------------------------------------ without payload: byte-identical

@pytest.mark.parametrize("prompt", LEGACY_PROMPTS)
@pytest.mark.parametrize("couple_enabled", [False, True])
@pytest.mark.parametrize("seed", [0, 5, 991])
def test_no_payload_is_byte_identical(prompt, couple_enabled, seed):
    got = preview.preview_response(prompt, seed, load=load(), couple_enabled=couple_enabled)
    assert dumps(got) == dumps(legacy_body(prompt, seed, load()()))


def test_no_payload_random_seed_and_errors():
    got = preview.preview_response("~Alice", None, load=load(), new_seed=lambda: 123456)
    assert dumps(got) == dumps(legacy_body("~Alice", None, load()()))
    assert got["from_field"] is False and got["seed"] == 123456
    got = preview.preview_response("~Alice", -1, load=load(), new_seed=lambda: 123456)
    assert got["seed"] == 123456 and got["from_field"] is False
    cyc = {"a": {"category": "C", "text": "~b"}, "b": {"category": "C", "text": "~a"}}
    assert preview.preview_response("~a", 1, load=load(cyc)) == legacy_body("~a", 1, cyc)
    assert "error" in preview.preview_response("~a", 1, load=load(cyc))


def test_unreadable_blocks_file():
    def broken():
        raise storage.BlocksFileError("blocks.json is broken")
    assert preview.preview_response("~Alice", 1, load=broken) == {"error": "blocks.json is broken"}
    assert preview.preview_response("~Alice", 1, load=broken, couple_payload=couple_payload(),
                                    couple_enabled=True) == {"error": "blocks.json is broken"}


# ------------------------------------------------------------------ setting off / Couple off / not Basic

def test_setting_off_ignores_payload_but_notes_couple_on():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), couple_enabled=False)
    legacy = legacy_body(H_BG_FIRST, SEED, load()())
    assert got.pop("notes") == [preview.NOTE_INTEGRATION_OFF]
    assert dumps(got) == dumps(legacy)
    assert preview.NOTE_INTEGRATION_OFF == ("Forge Couple is on, but PromptBlocks' Couple integration is off"
                                            " (Settings -> PromptBlocks)")


def test_setting_off_couple_disabled_is_identical():
    got = run(H_BG_FIRST, couple_payload=couple_payload(enable=False, separator="/n"), couple_enabled=False)
    assert dumps(got) == dumps(legacy_body(H_BG_FIRST, SEED, load()()))


@pytest.mark.parametrize("payload", [
    couple_payload(enable=False),
    couple_payload(use_tile=True),
    {"enable": "yes"},          # unreadable
    "not a dict",
])
def test_no_regions_is_identical(payload):
    got = run(H_BG_FIRST, couple_payload=payload)
    assert dumps(got) == dumps(legacy_body(H_BG_FIRST, SEED, load()()))


def test_prompt_without_separator_is_identical():
    got = run("~Alice, ~Bella", couple_payload=couple_payload(), ad_payload=ad_payload())
    assert dumps(got) == dumps(legacy_body("~Alice, ~Bella", SEED, load()()))


@pytest.mark.parametrize("mode", ["Advanced", "Mask"])
def test_not_basic_mode_keeps_today_expansion_with_note(mode):
    got = run(H_BG_FIRST, couple_payload=couple_payload(mode=mode))
    assert got.pop("notes") == [couple.WARN_MODE.format(mode=mode)]
    assert dumps(got) == dumps(legacy_body(H_BG_FIRST, SEED, load()()))


# ------------------------------------------------------------------ Basic: regions

def generated(prompt, separator="\n", background="first", seed=SEED):
    """What Generate makes of `prompt` for image 0 (generate.process uses picks.expand_recorded)."""
    uses = []
    text = picks.expand_recorded([prompt], [seed], load()(), uses=uses,
                                 regions={"separator": separator, "background": background})[0][0]
    return text, uses[0]


def test_basic_horizontal_background_first_regions():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload())
    text, _ = generated(H_BG_FIRST)
    assert got["text"] == text
    assert got["regions"] == [
        {"label": "Background", "text": "masterpiece, 2girls, forest"},
        {"label": "Region 1", "text": "2girls, 1girl, alice, blonde hair, armor"},
        {"label": "Region 2", "text": "2girls, 1girl, bella, red hair, red dress, <lora:alice:0.8>"},
    ]


def test_background_last_and_none():
    prompt = "~Alice\n~Bella\nmasterpiece, ~Light"
    got = run(prompt, couple_payload=couple_payload(background="Last Line"))
    assert [r["label"] for r in got["regions"]] == ["Region 1", "Region 2", "Background"]
    assert got["text"] == generated(prompt, background="last")[0]
    got = run(prompt, couple_payload=couple_payload(background="None"))
    assert [r["label"] for r in got["regions"]] == ["Region 1", "Region 2", "Region 3"]
    assert got["text"] == generated(prompt, background=None)[0]


def test_regions_slot_isolation_shown():
    # ~Alice.armor in region 1 must not remove Bella's own outfit in region 2 (prompt-wide it would).
    prompt = "best\n~Alice.armor\n~Bella"
    got = run(prompt, couple_payload=couple_payload())
    assert got["regions"][2]["text"].startswith("1girl, bella, red hair, red dress")
    plain = legacy_body(prompt, SEED, load()())["text"]
    assert "red dress" not in plain


def test_common_region_slot_reaches_every_region():
    prompt = "~Snow\n~Alice\n~Bella"
    got = run(prompt, couple_payload=couple_payload())
    assert "armor" not in got["regions"][1]["text"] and "red dress" not in got["regions"][2]["text"]


def test_custom_separator_and_escaped_newline():
    prompt = "best & ~Alice & ~Bella"
    got = run(prompt, couple_payload=couple_payload(separator=" & ", background="None"))
    assert [r["text"] for r in got["regions"]][0] == "best"
    assert len(got["regions"]) == 3
    assert got["text"] == generated(prompt, separator=" & ", background=None)[0]
    # Couple's own rule: the two characters "\n" in the box mean a new line.
    got = run(H_BG_FIRST, couple_payload=couple_payload(separator="\\n"))
    assert len(got["regions"]) == 3 and "notes" not in got


def test_separator_typo_hint():
    prompt = "best/n~Alice/n~Bella"
    got = run(prompt, couple_payload=couple_payload(separator="/n"), ad_payload=ad_payload())
    assert got["notes"][0] == preview.NOTE_SEPARATOR
    assert preview.NOTE_SEPARATOR == ("Couple separator '/n' is literal text; use \\n or leave it empty"
                                      " for new lines")
    assert len(got["regions"]) == 3  # Couple itself splits on the literal "/n"
    # Integration off: hint and the integration note, nothing else.
    got = run(prompt, couple_payload=couple_payload(separator="/n"), couple_enabled=False)
    assert got["notes"] == [preview.NOTE_INTEGRATION_OFF, preview.NOTE_SEPARATOR]
    assert "regions" not in got
    # Couple off: no hint.
    got = run(prompt, couple_payload=couple_payload(enable=False, separator="/n"))
    assert "notes" not in got


# ------------------------------------------------------------------ ADetailer per face

def test_automatic_face_parts_for_empty_ad_prompt():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload(""), keep_loras=False)
    # Background + own line, subject counts removed, block ADetailer texts of the region (+ common), and
    # with "Keep main LoRAs" off the main prompt's LoRA tags (as ADetailer's own empty-prompt fallback).
    assert got["ad_parts"] == [
        {"label": "ADetailer face 1",
         "text": "masterpiece, forest, alice, blonde hair, armor, soft light, blue eyes, <lora:alice:0.8>"},
        {"label": "ADetailer face 2",
         "text": "masterpiece, forest, bella, red hair, red dress, soft light, green eyes, <lora:alice:0.8>"},
    ]
    # The 1st tab's "every face" line is replaced by the face lines; other tabs stay.
    assert [t["tab"] for t in got["adetailer"]["tabs"]] == [3]
    assert "notes" not in got  # ad_sort not known -> no sort warning


def test_face_parts_same_as_the_hook():
    # The preview's parts equal what ImagePlan.route gives at Generate for the same image (+ LoRA sync).
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload(""))
    from pb_core import ad_regions
    r = picks.expand_one(H_BG_FIRST, load()(), SEED, {"separator": "\n", "background": "first"})
    text = r.text
    assert text == generated(H_BG_FIRST)[0]
    plan = ad_regions.image_plan(load()(), r.structure, text, SEED)
    want = adetailer.sync_loras(plan.route(0, "", [text])[0], text)
    assert [p["text"] for p in got["ad_parts"]] == want
    assert all(p["text"].endswith("<lora:alice:0.8>") for p in got["ad_parts"])


def test_user_ad_prompt_parts_get_region_additions():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload("detailed face [SEP] smile"),
              keep_loras=False)
    assert [p["text"] for p in got["ad_parts"]] == ["detailed face, soft light, blue eyes",
                                                    "smile, soft light, green eyes"]
    # [PROMPT] / an empty part become the main prompt (ADetailer's own rule).
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload("[PROMPT], x [SEP] y"),
              keep_loras=False)
    assert got["ad_parts"][0]["text"].startswith(got["text"] + ", x")


def test_non_routed_model_gives_no_face_lines():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload(model="hand_yolov8n.pt"))
    assert "ad_parts" not in got
    assert [t["tab"] for t in got["adetailer"]["tabs"]] == [1, 3]
    assert "regions" in got


@pytest.mark.parametrize("ad", [ad_payload(enable=False), ad_payload(tab_enable=False)])
def test_adetailer_off_or_tab_off_gives_no_face_lines(ad):
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad)
    assert "ad_parts" not in got


def test_adetailer_not_readable_shows_additions_per_face():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=None)
    assert got["ad_parts"] == [{"label": "ADetailer face 1", "text": "+ soft light, blue eyes"},
                               {"label": "ADetailer face 2", "text": "+ soft light, green eyes"}]
    blocks = {**BLOCKS, "Light": {"category": "PBg", "text": "forest"},
              "Bella": {"category": "PChar", "text": "bella"}}
    got = run(H_BG_FIRST, blocks=blocks, couple_payload=couple_payload(), ad_payload={"enable": "?"})
    assert [p["text"] for p in got["ad_parts"]] == ["+ blue eyes", preview.NOTHING_ADDED]


@pytest.mark.parametrize("kw", [{"add_adetailer": False}, {"adetailer_enabled": False}])
def test_add_adetailer_off_or_integration_off(kw):
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload(), **kw)
    assert "ad_parts" not in got
    assert got["adetailer"]["tabs"] == []  # Generate adds nothing then
    assert "regions" in got


def test_vertical_no_face_lines_note():
    got = run(H_BG_FIRST, couple_payload=couple_payload(direction="Vertical"), ad_payload=ad_payload())
    assert "ad_parts" not in got
    assert got["notes"] == [couple.WARN_VERTICAL]
    assert [r["label"] for r in got["regions"]] == ["Background", "Region 1", "Region 2"]
    # ADetailer off -> no Vertical note.
    got = run(H_BG_FIRST, couple_payload=couple_payload(direction="Vertical"), ad_payload=ad_payload(enable=False))
    assert "notes" not in got


def test_sort_warning_when_routed():
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload(), ad_sort="None")
    assert got["notes"] == [couple.WARN_SORT.format(value="None")]
    got = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload(),
              ad_sort=couple.AD_SORT_LEFT_TO_RIGHT)
    assert "notes" not in got


def test_block_text_with_separator_is_regions():
    # Section 54.6 / step 3c: a block text with a new line is structural; its lines are real regions
    # (labels, slots and face parts from the final structure), no "separator inside a block" note any more.
    blocks = {**BLOCKS, "Two": {"category": "X", "text": "a\nb"}}
    got = run("best\n~Two\n~Bella", blocks=blocks, couple_payload=couple_payload(), ad_payload=ad_payload(),
              keep_loras=False)
    assert "notes" not in got
    assert got["regions"] == [{"label": "Background", "text": "best"}, {"label": "Region 1", "text": "a"},
                              {"label": "Region 2", "text": "b"},
                              {"label": "Region 3", "text": "1girl, bella, red hair, red dress"}]
    assert [p["text"] for p in got["ad_parts"]] == ["best, a", "best, b", "best, bella, red hair, red dress, green eyes"]


def test_regions_deterministic():
    a = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload())
    b = run(H_BG_FIRST, couple_payload=couple_payload(), ad_payload=ad_payload())
    assert a == b


def test_couple_args_mapping():
    assert preview.couple_args(None) is None
    args = preview.couple_args(couple_payload())
    assert couple.parse_args(args).settings == {"separator": "\n", "background": regions.FIRST,
                                                "direction": "horizontal", "mode": "basic", "hires": False,
                                                "common_parser": "off"}
    assert preview.ad_state({"enable": True}) is None
    assert preview.ad_state(ad_payload("x")) == {"enable": True, "tab_enable": True,
                                                 "model": "face_yolov8n.pt", "prompt": "x"}
