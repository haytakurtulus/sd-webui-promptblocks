"""Review fixes for sections 52 / 53 (Forge Couple regions, ADetailer routing, preview):
1. per-region draws for ADetailer texts (section 54: own key scope ad/r{k}/... with the image seed; the
   former ad_regions.region_seed is gone),
2. per-region occupied slots in the preview ("region_slots"),
3. a region's own %Category pick wins over the common line's for its forced ADetailer picks,
4. the "/n" separator note only for a real "/n" typo,
5. Forge Couple Common Prompts definition spanning the separator (couple.WARN_COMMON)."""
import copy
import json

import pytest

from pb_core import ad_regions, adetailer, bans, couple, expansion, picks, preview, storage


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


PX = {f"x{i}": {"category": "PX", "text": f"px{i}"} for i in range(6)}
BLOCKS = {
    "Alice": {"category": "PChar", "text": "1girl, alice", "adetailer": ["%PX", "", "", ""],
              "subs": [{"name": "armor", "text": "armor", "mode": "include", "slot": "Outfit"}]},
    "Bella": {"category": "PChar", "text": "1girl, bella", "adetailer": ["%PX", "", "", ""],
              "subs": [{"name": "dress", "text": "red dress", "mode": "include", "slot": "Outfit"}]},
    "Snow": {"category": "PBg", "text": "snowfield", "slot": "Outfit"},
    "Hat": {"category": "PBg", "text": "hat", "slot": "Head"},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "tears"},
    "calm": {"category": "PEmo", "text": "calm"},
    **PX,
}


def load(blocks=BLOCKS):
    return lambda: json.loads(json.dumps(blocks))


def couple_payload(enable=True, mode="Basic", separator="", direction="Horizontal", background="First Line",
                   **extra):
    return {"enable": enable, "compatibility": True, "mode": mode, "separator": separator,
            "direction": direction, "background": background, **extra}


def run(prompt, seed=7, blocks=BLOCKS, **kw):
    kw.setdefault("couple_enabled", True)
    return preview.preview_response(prompt, seed, load=load(blocks), **kw)


def expand(prompt, seed, blocks=BLOCKS, background="first"):
    # Section 54 step 3c: Generate's Couple path (engine v2 lines).
    return picks.expand_one(prompt, blocks, seed, {"separator": "\n", "background": background})


def plan(prompt, seed, blocks=BLOCKS, background="first"):
    r = expand(prompt, seed, blocks, background)
    return ad_regions.image_plan(blocks, r.structure, r.text, seed), r.structure


# ------------------------------------------------------------------ 1. per-region seeds

def test_region_additions_use_the_image_seed_in_their_own_scope():
    # Section 54 step 3b (replaces the region_seed test): region k's ADetailer texts are drawn with the
    # IMAGE seed in the key scope ad/r{k}/{block}/tab{t}; step 3c: forced = the structure line's "forced"
    # (own line, then the background's), occupied = its "occupied", bans = used_bans of both lines' uses.
    assert not hasattr(ad_regions, "region_seed")
    prompt = "bg\n~Alice\n~Bella"
    for seed in range(20):
        p, st = plan(prompt, seed)
        alice, bella = p.additions[0]
        bg = st["lines"][0]
        for k, (name, got) in enumerate((alice[0], bella[0])):
            line = st["lines"][k + 1]
            want = expansion.ad_text("%PX", BLOCKS, seed, block=name, tab=0, region=k, forced=line["forced"],
                                     occupied=line["occupied"],
                                     bans=bans.used_bans(BLOCKS, bg["uses"] + line["uses"]))
            assert got == want


def test_unforced_category_in_adetailer_text_differs_between_regions():
    prompt = "bg\n~Alice\n~Bella"
    differ = 0
    for seed in range(40):
        p1, _ = plan(prompt, seed)
        p2, _ = plan(prompt, seed)
        assert p1.additions == p2.additions  # deterministic per seed
        alice, bella = p1.additions[0]
        assert alice[0][0] == "Alice" and bella[0][0] == "Bella"
        if alice[0][1] != bella[0][1]:
            differ += 1
    assert differ > 10


def test_preview_face_parts_use_region_seeds():
    ad = {"enable": True, "tab_enable": True, "model": "face_yolov8n.pt", "prompt": ""}
    differ = 0
    for seed in range(30):
        got = run("bg\n~Alice\n~Bella", seed, couple_payload=couple_payload(), ad_payload=ad)
        again = run("bg\n~Alice\n~Bella", seed, couple_payload=couple_payload(), ad_payload=ad)
        assert got["ad_parts"] == again["ad_parts"]
        a, b = (p["text"].rsplit(", ", 1)[-1] for p in got["ad_parts"])
        if a != b:
            differ += 1
    assert differ > 5


def test_region_free_additions_keep_the_image_seed():
    # Without regions the ADetailer texts use the image's own seed in the scope ad/all/{block}/tab{t}.
    r = picks.expand_one("~Alice", BLOCKS, 3)
    got = adetailer.image_additions(BLOCKS, r.uses, 3, occupied=r.occupied)
    want = adetailer.resolve_text("%PX", BLOCKS, 3, {"PChar": "Alice"}, {}, block="Alice", tab=0,
                                  occupied=r.occupied)
    assert got[0] == [("Alice", want)]
    seen = {adetailer.image_additions(BLOCKS, r.uses, s)[0][0][1] for s in range(40)}
    assert len(seen) > 3  # drawn per image seed


# ------------------------------------------------------------------ 3. region picks win over common picks

def _seed_where_picks_differ(prompt, background):
    for seed in range(200):
        uses = expand(prompt, seed, background=background).uses
        common = [u["block"] for u in uses if u.get("via") == "category" and u["region"] is None]
        own = [u["block"] for u in uses if u.get("via") == "category" and u["region"] == 0]
        if common and own and common[0] != own[0]:
            return seed, common[0], own[0]
    raise AssertionError("no seed found")


@pytest.mark.parametrize("background,prompt", [
    ("first", "%PEmo\n~Alice, %PEmo\n~Bella"),
    ("last", "~Alice, %PEmo\n~Bella\n%PEmo"),
])
def test_region_category_pick_overrides_common_pick(background, prompt):
    blocks = copy.deepcopy(BLOCKS)
    blocks["Alice"]["adetailer"] = ["%PEmo eyes", "", "", ""]
    seed, common, own = _seed_where_picks_differ(prompt, background)
    p, _ = plan(prompt, seed, blocks, background)
    text = blocks[own]["text"]
    assert ("Alice", text + " eyes") in p.additions[0][0]
    # Bella's region has no own %PEmo pick: the common pick is forced there.
    blocks["Bella"]["adetailer"] = ["%PEmo look", "", "", ""]
    p, _ = plan(prompt, seed, blocks, background)
    assert ("Bella", blocks[common]["text"] + " look") in p.additions[0][1]


# ------------------------------------------------------------------ 2. per-region occupied slots

def test_preview_region_slots():
    got = run("best\n~Alice.armor\n~Bella", couple_payload=couple_payload())
    assert got["region_slots"] == [{"label": "Region 1", "slots": ["Outfit"]}]
    # The common line's occupancy reaches every region.
    got = run("~Snow\n~Alice\n~Bella, ~Hat", couple_payload=couple_payload())
    assert got["region_slots"] == [{"label": "Background", "slots": ["Outfit"]},
                                   {"label": "Region 1", "slots": ["Outfit"]},
                                   {"label": "Region 2", "slots": ["Head", "Outfit"]}]
    got = run("~Alice\n~Bella.dress\n~Hat", couple_payload=couple_payload(background="Last Line"))
    assert got["region_slots"] == [{"label": "Region 1", "slots": ["Head"]},
                                   {"label": "Region 2", "slots": ["Head", "Outfit"]},
                                   {"label": "Background", "slots": ["Head"]}]
    got = run("best\n~Alice\n~Bella", couple_payload=couple_payload())
    assert got["region_slots"] == []


def test_preview_region_slots_chance_take_per_region():
    blocks = copy.deepcopy(BLOCKS)
    blocks["Maid"] = {"category": "POutfit", "text": "maid", "slot": "Outfit"}
    got = run("best\n~Alice, %POutfit?100\n~Bella", blocks=blocks, couple_payload=couple_payload())
    assert got["region_slots"] == [{"label": "Region 1", "slots": ["Outfit"]}]


def test_preview_without_regions_has_no_region_slots():
    got = run("~Alice.armor, ~Bella", couple_payload=couple_payload())
    assert "region_slots" not in got and got["occupied_slots"] == ["Outfit"]
    got = preview.preview_response("~Alice.armor", 1, load=load())
    assert "region_slots" not in got


# ------------------------------------------------------------------ 4. "/n" separator note

@pytest.mark.parametrize("sep,note", [
    ("/n", True), (" /n ", True), ("/n/n", True), ("/n\\n", True), ("/n /n", True),
    ("x/next", False), ("a/n", False), ("/nx", False), ("", False), ("\\n", False), ("|", False),
])
def test_separator_typo_note_only_for_real_typo(sep, note):
    got = run("best\n~Alice", couple_payload=couple_payload(separator=sep))
    assert (preview.NOTE_SEPARATOR in got.get("notes", [])) is note


# ------------------------------------------------------------------ 5. Common Prompts

def couple_list_args(common_parser="{ }"):
    return [True, True, "Basic", "", "Horizontal", "First Line", 0.5, [[0, 0.5, 0, 1, 1]], common_parser,
            False, True, None, -1, -1, 0.5, "", False]


def test_parse_args_common_parser():
    assert couple.parse_args(couple_list_args()).settings["common_parser"] == "{ }"
    assert couple.parse_args(couple_list_args("< >")).settings["common_parser"] == "< >"
    assert couple.parse_args(couple_list_args("off")).settings["common_parser"] == "off"
    assert couple.parse_args(couple_list_args(None)).settings["common_parser"] == "off"
    d = {"enable": True, "disable_hr": True, "mode": "Basic", "separator": "", "direction": "Horizontal",
         "background": "None"}
    assert couple.parse_args(d).settings["common_parser"] == "off"
    assert couple.parse_args({**d, "common_parser": "< >"}).settings["common_parser"] == "< >"


def _warn(prompt, parser_value, separator="\n"):
    r = couple.parse_args(couple_list_args(parser_value)[:3] + [separator] + couple_list_args(parser_value)[4:])
    # `used` (whether the generation has Couple regions) is computed by generate / preview from the final
    # line structures; these prompts make regions exactly when they contain the separator.
    return couple.warnings(r, [prompt], [prompt], used=separator in prompt)


def test_common_warning_text():
    assert couple.WARN_COMMON.format(syntax="{ }").isascii()


@pytest.mark.parametrize("prompt,parser_value,warn", [
    ("{c: 1girl,\nred hair}\n~Alice", "{ }", True),
    ("{c: 1girl, red hair}\n{c}\nx", "{ }", False),          # definition on one line
    ("{c: 1girl,\nred hair}\nx", "off", False),
    ("{c: 1girl,\nred hair}\nx", "< >", False),               # other syntax
    ("<c: 1girl,\nred hair>\nx", "< >", True),
    ("{c\n}\nx", "{ }", False),                                # no ":" -> not a definition
    ("a\nb", "{ }", False),
])
def test_common_definition_spanning_separator(prompt, parser_value, warn):
    got = _warn(prompt, parser_value)
    want = couple.WARN_COMMON.format(syntax=parser_value)
    assert (want in got) is warn


def test_common_warning_custom_separator_and_no_regions():
    assert couple.WARN_COMMON.format(syntax="{ }") in _warn("{c: a | b} | x", "{ }", separator=" | ")
    assert _warn("{c: a\nb}", "{ }", separator=" | ") == []  # no regions used


def test_preview_common_note():
    prompt = "{c: best,\nquality}\n~Alice\n~Bella"
    got = run(prompt, couple_payload=couple_payload(common_parser="{ }"))
    assert couple.WARN_COMMON.format(syntax="{ }") in got["notes"]
    got = run(prompt, couple_payload=couple_payload())  # not sent -> "off"
    assert "notes" not in got or all("Common Prompts" not in n for n in got["notes"])
    assert preview.couple_args(couple_payload(common_parser="< >"))["common_parser"] == "< >"
