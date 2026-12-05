"""'Create block from LoRA' assistant, step 1 (design notes section 47). Fake LoRA files in tmp_path only."""

import json
import os
import struct

import pytest

from pb_core import lora_info as li
from pb_core import parser


# ---------------------------------------------------------------- fake files

def write_safetensors(path, metadata=None, header=None, raw=None):
    """A fake .safetensors file: 8-byte LE length + JSON header (+ a few fake tensor bytes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        path.write_bytes(raw)
        return path
    if header is None:
        header = {"w": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}
        if metadata is not None:
            header["__metadata__"] = metadata
    data = json.dumps(header).encode("utf-8")
    path.write_bytes(struct.pack("<Q", len(data)) + data + b"\x00\x00")
    return path


def tag_meta(freq, img_count=None, **extra):
    meta = {"ss_tag_frequency": json.dumps(freq)}
    if img_count is not None:
        meta["ss_dataset_dirs"] = json.dumps({k: {"n_repeats": 10, "img_count": img_count} for k in freq})
    meta.update(extra)
    return meta


def write_civitai(path, name="Saber", tags=("character",), words=("saber",), base="Illustrious",
                  mtype="LORA"):
    side = path.with_name(path.stem + ".civitai.info")
    side.write_text(json.dumps({"model": {"name": name, "type": mtype, "tags": list(tags)},
                                "trainedWords": list(words), "baseModel": base}), encoding="utf-8")
    return side


def write_user(path, **fields):
    side = path.with_name(path.stem + ".json")
    side.write_text(json.dumps(fields), encoding="utf-8")
    return side


@pytest.fixture
def lora(tmp_path):
    return write_safetensors(tmp_path / "Lora" / "saber_v2.safetensors", {"ss_output_name": "saberOut"})


BLOCKS = {
    "Saber": {"category": "PCharacter", "text": "saber", "lora": "<lora:saber_v2:0.8>"},
    "Rin": {"category": "PCharacter", "text": "rin"},
    "Pose1": {"category": "PPose", "text": "running"},
}


# ---------------------------------------------------------------- header parsing

def test_header_normal(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_output_name": "abc", "modelspec.title": "T",
                                                      "ss_num_train_images": "30"})
    meta, reason = li.read_header(str(p))
    assert reason == "" and meta["ss_output_name"] == "abc"
    info = li.read_lora(p)
    h = info["header"]
    assert h["ok"] and h["output_name"] == "abc" and h["title"] == "T" and h["num_images"] == 30


def test_header_without_metadata(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", None)
    meta, reason = li.read_header(str(p))
    assert meta == {} and "no __metadata__" in reason
    h = li.read_lora(p)["header"]
    assert not h["ok"] and "no __metadata__" in h["reason"]


def test_header_huge_length_is_not_read(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", raw=struct.pack("<Q", 2 ** 40) + b"{}")
    meta, reason = li.read_header(str(p))
    assert meta is None and "cap" in reason


@pytest.mark.parametrize("raw, word", [
    (struct.pack("<Q", 100) + b'{"__metadata__": {', "truncated"),
    (b"\x01\x02", "too short"),
    (b"", "too short"),
    (struct.pack("<Q", 5) + b"{oops", "JSON"),
    (struct.pack("<Q", 4) + b"\xff\xfe\xfa\xfb", "UTF-8"),
    (struct.pack("<Q", 2) + b"[]", "object"),
])
def test_header_broken(tmp_path, raw, word):
    p = write_safetensors(tmp_path / "a.safetensors", raw=raw)
    meta, reason = li.read_header(str(p))
    assert meta is None and word in reason
    info = li.read_lora(p)
    assert not info["header"]["ok"] and word in info["header"]["reason"]


def test_header_bad_tag_frequency_keeps_rest(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_tag_frequency": "{nope", "ss_output_name": "x"})
    h = li.read_lora(p)["header"]
    assert h["ok"] and h["output_name"] == "x" and h["tag_frequency"] == {} and "JSON" in h["tag_reason"]


def test_tag_frequency_shares_with_and_without_img_count(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors",
                          tag_meta({"10_saber": {"saber (fate)": 19, "blonde_hair": 12, "1girl": 20}}, 20))
    freq = li.read_lora(p)["header"]["tag_frequency"]
    assert freq["saber (fate)"] == pytest.approx(0.95)
    assert freq["blonde hair"] == pytest.approx(0.6)   # underscores -> spaces
    # no ss_dataset_dirs: the most frequent tag stands for the image count
    p2 = write_safetensors(tmp_path / "b.safetensors", tag_meta({"5_x": {"a": 10, "b": 5}}))
    h = li.read_lora(p2)["header"]
    assert h["tag_frequency"] == {"a": 1.0, "b": 0.5} and h["tag_images"] == 10


# ---------------------------------------------------------------- sources missing / broken

def test_all_sources_missing(tmp_path):
    info = li.read_lora(tmp_path / "ghost.safetensors")
    assert info["stem"] == "ghost" and info["folder"] == str(tmp_path)
    assert not info["file_ok"]
    for key in ("civitai", "user", "header", "preview"):
        assert info[key]["ok"] is False and info[key]["reason"]
    assert li.classify(info)[0] == "unknown"
    d = li.draft_block(info, "unknown", {})
    assert d["name"] == "Ghost" and d["lora"] == "<lora:ghost:1>" and d["text"] == ""
    joined = " ".join(d["notes"])
    for label in ("Civitai info skipped", "Forge metadata (.json) skipped", "File header skipped",
                  "Preview image skipped", "No trigger words", "Kind unknown", "LoRA file"):
        assert label in joined


@pytest.mark.parametrize("content, word", [
    (b"{broken", "bad JSON"),
    (b"\xff\xfe\x00garbage", "UTF-8"),
    (b"[1, 2]", "not a JSON object"),
])
def test_broken_sidecars_are_skipped(lora, content, word):
    lora.with_name(lora.stem + ".civitai.info").write_bytes(content)
    lora.with_name(lora.stem + ".json").write_bytes(content)
    info = li.read_lora(lora)
    assert not info["civitai"]["ok"] and word in info["civitai"]["reason"]
    assert not info["user"]["ok"] and word in info["user"]["reason"]
    li.draft_block(info, li.classify(info)[0], BLOCKS)  # never raises


def test_sidecars_with_wrong_field_types(lora):
    side = lora.with_name(lora.stem + ".civitai.info")
    side.write_text(json.dumps({"model": "x", "trainedWords": [1, None, " a "], "baseModel": 5}), "utf-8")
    write_user(lora, **{"activation text": 7, "preferred weight": "abc"})
    info = li.read_lora(lora)
    assert info["civitai"]["ok"] and info["civitai"]["trained_words"] == ["a"]
    assert info["civitai"]["name"] == "" and info["civitai"]["base_model"] == ""
    d = li.draft_block(info, "style", {})
    assert d["text"] == "a" and d["lora"] == "<lora:saber_v2:1>"


def test_utf8_bom_sidecar(lora):
    lora.with_name(lora.stem + ".json").write_bytes(
        "﻿".encode("utf-8") + json.dumps({"activation text": "x"}).encode("utf-8"))
    assert li.read_lora(lora)["user"]["activation_text"] == "x"


def test_not_safetensors(tmp_path):
    p = tmp_path / "old.pt"
    p.write_bytes(b"whatever")
    h = li.read_lora(p)["header"]
    assert not h["ok"] and "safetensors" in h["reason"]


def test_preview_found(lora):
    (lora.parent / (lora.stem + ".preview.png")).write_bytes(b"png")
    info = li.read_lora(lora)
    assert info["preview"]["ok"]
    assert li.draft_block(info, "style", {})["thumb_source"] == str(lora.parent / "saber_v2.preview.png")


# ---------------------------------------------------------------- classify

@pytest.mark.parametrize("tags, kind", [
    (["character", "style", "concept"], "character"),
    (["style", "clothing"], "clothing"),
    (["concept", "style"], "style"),
    (["anime", "concept"], "concept"),
    (["poses"], "concept"),
])
def test_classify_civitai_order(lora, tags, kind):
    write_civitai(lora, tags=tags)
    got, reason = li.classify(li.read_lora(lora))
    assert got == kind and reason.startswith("Civitai tags:")


def test_classify_civitai_tags_case_insensitive(lora):
    write_civitai(lora, tags=["Character"])
    assert li.classify(li.read_lora(lora))[0] == "character"


def test_classify_civitai_type_poses(lora):
    write_civitai(lora, tags=["anime"], mtype="Poses")
    assert li.classify(li.read_lora(lora)) == ("concept", "Civitai type: Poses")


def test_civitai_wins_over_heuristic(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors",
                          tag_meta({"1_a": {"saber (fate)": 10, "blonde hair": 10}}, 10))
    write_civitai(p, tags=["style"])
    assert li.classify(li.read_lora(p))[0] == "style"


def test_heuristic_character(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", tag_meta(
        {"10_saber": {"1girl": 20, "saber (fate)": 19, "blonde hair": 13, "green eyes": 12, "armor": 5}}, 20))
    kind, reason = li.classify(li.read_lora(p))
    assert kind == "character"
    assert reason == "Training tags: 'saber (fate)' in 95% of images"


def test_heuristic_name_without_parenthesis(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", tag_meta(
        {"1_x": {"1girl": 10, "solo": 10, "lumistarfall": 9, "long hair": 10, "red hair": 7}}, 10))
    assert li.classify(li.read_lora(p)) == ("character", "Training tags: 'lumistarfall' in 90% of images")


@pytest.mark.parametrize("freq", [
    {"1girl": 10, "solo": 10, "blonde hair": 10},                 # no name-like tag
    {"saber (fate)": 10, "1girl": 10},                            # no hair / eye colour tag
    {"saber (fate)": 7, "blonde hair": 10},                       # name tag under 80%
    {"saber (fate)": 10, "blonde hair": 5},                       # colour tag under 60%
    {"looking at viewer": 10, "simple background": 10, "blue eyes": 10},
])
def test_heuristic_unknown(tmp_path, freq):
    p = write_safetensors(tmp_path / "a.safetensors", tag_meta({"1_x": freq}, 10))
    kind, reason = li.classify(li.read_lora(p))
    assert kind == "unknown" and reason


# ---------------------------------------------------------------- names

def name_for(tmp_path, model_name=None, stem="file", blocks=None):
    p = write_safetensors(tmp_path / f"{stem}.safetensors", {"x": "y"})
    if model_name is not None:
        write_civitai(p, name=model_name)
    return li.draft_block(li.read_lora(p), "character", blocks or {})["name"]


@pytest.mark.parametrize("model_name, expected", [
    ("Saber (Fate/Stay Night) [Illustrious] | 3 outfits", "Saber"),
    ("lumi starfall", "LumiStarfall"),
    ("Ćirila Fióna", "CirilaFiona"),
    ("2B NieR Automata", "Lora2BNieRAutomata"),
    ("A very very long model name that goes on forever", "AVeryVeryLongModelName"),
])
def test_block_names(tmp_path, model_name, expected):
    name = name_for(tmp_path, model_name)
    assert name == expected
    assert parser.is_valid_name(name) and len(name) <= li.NAME_LEN


def test_name_all_unicode_falls_back_to_stem(tmp_path):
    assert name_for(tmp_path, "セイバー", stem="saber_lora-v2") == "SaberLoraV2"


def test_name_nothing_usable(tmp_path):
    name = name_for(tmp_path, "セイバー", stem="セイバー")
    assert name == "LoraBlock"


def test_name_single_long_word_is_cut(tmp_path):
    name = name_for(tmp_path, "x" * 60)
    assert name == "X" + "x" * (li.NAME_LEN - 1)


def test_name_collisions(tmp_path):
    blocks = {"Saber": {}, "saber_2": {}, "Saber_3": {}}
    assert name_for(tmp_path, "Saber", blocks=blocks) == "Saber_4"
    assert name_for(tmp_path, "Rin", blocks=blocks) == "Rin"


def test_name_from_stem_without_civitai(tmp_path):
    assert name_for(tmp_path, None, stem="9lives_style") == "Lora9livesStyle"


# ---------------------------------------------------------------- category

def test_category_existing_with_most_blocks():
    blocks = {"a": {"category": "MyCharacters"}, "b": {"category": "PCharacter"},
              "c": {"category": "PCharacter"}, "d": {"category": "Other"}}
    assert li.choose_category("character", blocks) == "PCharacter"


def test_category_tie_alphabetical_and_case_insensitive():
    blocks = {"a": {"category": "zCHARACTER"}, "b": {"category": "aCharacter"}}
    assert li.choose_category("character", blocks) == "aCharacter"


@pytest.mark.parametrize("kind, cats, expected", [
    ("clothing", ["PCharacter", "MyOutfits"], "MyOutfits"),
    ("clothing", ["Clothing"], "Clothing"),
    ("concept", ["PPose", "PPose", "PConcept"], "PPose"),
    ("style", ["ArtStyle"], "ArtStyle"),
])
def test_category_kind_words(kind, cats, expected):
    blocks = {f"b{i}": {"category": c} for i, c in enumerate(cats)}
    assert li.choose_category(kind, blocks) == expected


@pytest.mark.parametrize("kind, expected", [
    ("character", "PCharacter"), ("style", "PStyle"), ("clothing", "POutfit"), ("concept", "PConcept"),
    ("unknown", ""),
])
def test_category_defaults(kind, expected):
    assert li.choose_category(kind, {"a": {"category": "Other"}, "b": "broken"}) == expected


# ---------------------------------------------------------------- weight

@pytest.mark.parametrize("weight, expected", [
    (0.8, "0.8"), (0.75, "0.75"), (1, "1"), (1.0, "1"), (0, "1"), (-0.5, "1"), (None, "1"),
    ("0.6", "0.6"), ("abc", "1"), (True, "1"), (float("nan"), "1"), (float("inf"), "1"),
])
def test_weight_rule(lora, weight, expected):
    write_user(lora, **{"preferred weight": weight})
    info = li.read_lora(lora)
    assert li.lora_weight(info) == expected
    assert li.draft_block(info, "style", {})["lora"] == f"<lora:saber_v2:{expected}>"


def test_weight_without_user_file(lora):
    assert li.draft_block(li.read_lora(lora), "style", {})["lora"] == "<lora:saber_v2:1>"


def test_lora_uses_stem_not_alias(lora):
    info = li.read_lora(lora)
    assert info["header"]["output_name"] == "saberOut"
    assert li.draft_block(info, "style", {})["lora"].startswith("<lora:saber_v2:")


# ---------------------------------------------------------------- text (see also round 3 below)

def char_lora(tmp_path, words, activation=None, freq=None):
    meta = tag_meta({"1_x": freq}, 10) if freq else {"x": "y"}
    p = write_safetensors(tmp_path / "Lora" / "chr.safetensors", meta)
    write_civitai(p, words=words)
    if activation is not None:
        write_user(p, **{"activation text": activation})
    return li.read_lora(p)


def test_draft_keys(tmp_path):
    d = li.draft_block(char_lora(tmp_path, ["a"]), "character", {})
    assert set(d) == {"name", "category", "text", "lora", "subs", "thumb_source", "notes"}


# ---------------------------------------------------------------- already used / base model

def test_already_used_by_stem_alias_and_case(lora):
    blocks = {
        "A": {"category": "C", "text": "x", "lora": "<lora:saber_v2:0.8>"},
        "B": {"category": "C", "text": "y, <lora:Saber_V2:1>"},      # other case: Forge would not load it
        "C": {"category": "C", "text": "z", "subs": [{"name": "s", "text": "<lora:saberOut:1>"}]},
        "D": {"category": "C", "text": "<lora:saber_v20:1>, <lora:other:1>"},
        "E": "broken",
    }
    info = li.read_lora(lora)
    assert li.used_by(info, blocks) == ["A", "C"]
    assert li.used_by_detail(info, blocks) == (["A"], ["C"])
    d = li.draft_block(info, "character", blocks)
    assert "LoRA already used by block A." in d["notes"]
    assert "LoRA already used via its alias 'saberOut' by block C." in d["notes"]


def test_not_used_no_note(lora):
    d = li.draft_block(li.read_lora(lora), "character", {"R": {"category": "C", "text": "<lora:x:1>"}})
    assert not any("already used" in n for n in d["notes"])


def test_base_model_note(lora):
    write_civitai(lora, base="Pony")
    info = li.read_lora(lora)
    d = li.draft_block(info, "character", {}, others_base=["Illustrious", "Illustrious", "Pony"])
    assert any("Pony differs from the usual Illustrious" in n for n in d["notes"])
    d = li.draft_block(info, "character", {}, others_base=["Pony"])
    assert not any("differs" in n for n in d["notes"])
    assert not any("differs" in n for n in li.draft_block(info, "character", {})["notes"])


def test_draft_does_not_modify_blocks(lora):
    import copy
    blocks = copy.deepcopy(BLOCKS)
    li.draft_block(li.read_lora(lora), "character", blocks)
    assert blocks == BLOCKS


# ---------------------------------------------------------------- list_loras

def test_list_loras_nested(tmp_path):
    root = tmp_path / "Lora"
    for rel in ("b.safetensors", "A.SAFETENSORS", "char/x/saber_v2.safetensors", "char/c.safetensors",
                "Yeni klasör/ç.safetensors"):
        write_safetensors(root / rel, raw=b"not even a header")  # never opened
    (root / "char" / "c.civitai.info").write_text("{}", "utf-8")
    (root / "old.pt").write_bytes(b"x")
    (root / "dir.safetensors").mkdir()
    blocks = {"Saber": {"category": "C", "text": "x", "lora": "<lora:saber_v2:1>"}, "Z": "broken",
              "Other": {"category": "C", "text": "<lora:Saber_V2:1>"}}
    got = li.list_loras(str(root), blocks)
    assert [e["path"] for e in got] == ["A.SAFETENSORS", "b.safetensors", "char/c.safetensors",
                                       "char/x/saber_v2.safetensors", "Yeni klasör/ç.safetensors"]
    assert {e["stem"]: e["used_by"] for e in got}["saber_v2"] == ["Saber"]
    assert all(e["used_by"] == [] for e in got if e["stem"] != "saber_v2")


def test_list_loras_missing_root(tmp_path):
    assert li.list_loras(str(tmp_path / "nope")) == []
    assert li.list_loras(None) == []


def test_list_loras_does_not_open_files(tmp_path, monkeypatch):
    root = tmp_path / "Lora"
    write_safetensors(root / "a.safetensors", {"x": "y"})

    def boom(*a, **k):
        raise AssertionError("list_loras must not open files")
    monkeypatch.setattr("builtins.open", boom)
    assert [e["path"] for e in li.list_loras(str(root))] == ["a.safetensors"]


def test_list_loras_many_files_fast(tmp_path):
    import time
    root = tmp_path / "Lora"
    for i in range(2000):
        sub = root / f"d{i % 10}"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / f"l{i}.safetensors").write_bytes(b"")
    t = time.perf_counter()
    got = li.list_loras(str(root), {f"B{i}": {"category": "C", "text": f"<lora:l{i}:1>"} for i in range(500)})
    assert len(got) == 2000 and sum(1 for e in got if e["used_by"]) == 500
    assert time.perf_counter() - t < 5


# ================================================================ round 2: review fixes

# ---- A1 Infinity / NaN / overflow

@pytest.mark.parametrize("value", ["Infinity", "NaN", "1e400", "-5", "abc", "3.5"])
def test_num_train_images_broken(tmp_path, value):
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_num_train_images": value})
    assert li.read_lora(p)["header"]["num_images"] is None


@pytest.mark.parametrize("img_count", [float("inf"), float("nan"), 2.5, True, -3, "10", None])
def test_img_count_broken_falls_back(tmp_path, img_count):
    meta = {"ss_tag_frequency": json.dumps({"1_x": {"a": 10, "b": 5}}),
            "ss_dataset_dirs": json.dumps({"1_x": {"img_count": img_count}})}
    p = write_safetensors(tmp_path / "a.safetensors", meta)
    h = li.read_lora(p)["header"]
    assert h["tag_frequency"] == {"a": 1.0, "b": 0.5} and h["tag_images"] == 10


def test_img_count_huge_values_do_not_overflow(tmp_path):
    meta = {"ss_tag_frequency": json.dumps({"1_x": {"a": 1e308, "b": 1}, "2_y": {"a": 1e308}}),
            "ss_dataset_dirs": json.dumps({"1_x": {"img_count": 1e308}, "2_y": {"img_count": 1e308}})}
    p = write_safetensors(tmp_path / "a.safetensors", meta)
    freq = li.read_lora(p)["header"]["tag_frequency"]
    assert freq["a"] == pytest.approx(1.0) and 0 <= freq["b"] < 1e-300
    li.classify(li.read_lora(p))


def test_tag_counts_infinite_or_string_ignored(tmp_path):
    raw = '{"1_x": {"a": Infinity, "b": NaN, "c": "7", "d": 4}}'
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_tag_frequency": raw})
    assert li.read_lora(p)["header"]["tag_frequency"] == {"d": 1.0}


# ---- A2 deeply nested JSON

DEEP = "[" * 100000 + "]" * 100000


def test_deep_json_sidecars(lora):
    lora.with_name(lora.stem + ".civitai.info").write_text(DEEP, "utf-8")
    lora.with_name(lora.stem + ".json").write_text(DEEP, "utf-8")
    info = li.read_lora(lora)
    assert info["civitai"]["reason"] == "bad JSON" and info["user"]["reason"] == "bad JSON"


def test_deep_json_header(tmp_path):
    data = DEEP.encode()
    p = write_safetensors(tmp_path / "a.safetensors", raw=struct.pack("<Q", len(data)) + data)
    assert li.read_header(str(p)) == (None, "header is not valid JSON")


def test_deep_json_tag_frequency(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_tag_frequency": DEEP, "ss_dataset_dirs": DEEP})
    h = li.read_lora(p)["header"]
    assert h["ok"] and h["tag_frequency"] == {} and "JSON" in h["tag_reason"]


# ---- A3 activation text without usable tags


# ---- A4 weight formatting

@pytest.mark.parametrize("weight, expected", [(0.0004, "1"), (0.0005, "0.001"), (1e20, "100000000000000000000"),
                                              (0.333333, "0.333"), (2.5, "2.5")])
def test_weight_formatting(lora, weight, expected):
    write_user(lora, **{"preferred weight": weight})
    got = li.lora_weight(li.read_lora(lora))
    assert got == expected and "e" not in got


# ---- A5 broken arguments never raise

@pytest.mark.parametrize("arg", [None, "", "a\0b", 5, b"\xff", object()])
def test_read_functions_never_raise(arg):
    li.read_header(arg)
    info = li.read_lora(arg)
    li.classify(info)
    li.draft_block(info, "character", {})


@pytest.mark.parametrize("info", [
    None, 5, "x", {}, {"civitai": "x"}, {"civitai": {"ok": True, "type": 5, "tags": "character"}},
    {"civitai": {"ok": True, "tags": [1, None, "STYLE"], "trained_words": [1, ["a"], "b", None]}},
    {"header": {"tag_frequency": {"saber (fate)": "1.0", "blonde hair": float("nan"), 3: 1.0}}},
    {"header": {"tag_frequency": ["x"]}, "user": {"activation_text": 5, "preferred_weight": [1]}},
    {"stem": 5, "preview": {"path": 3}},
])
def test_classify_and_draft_never_raise(info):
    kind, reason = li.classify(info)
    assert kind in li.KINDS and isinstance(reason, str)
    for k in li.KINDS + (None, 5, ["x"]):
        d = li.draft_block(info, k, {"a": "broken", "b": {"text": 5, "subs": "x", "lora": 3}},
                           others_base=5, duplicate_stem="yes")
        assert set(d) == {"name", "category", "text", "lora", "subs", "thumb_source", "notes"}
        assert parser.is_valid_name(d["name"])
    for blocks in (None, [1, 2], "x", {1: 2}):
        li.draft_block(info, "character", blocks)
        li.used_by(info, blocks)


@pytest.mark.parametrize("blocks", [[1, 2], None, "x", 5, {"a": None, "b": {"lora": 5, "text": ["x"]}}])
def test_used_lora_names_broken(blocks):
    assert li.used_lora_names(blocks) == {}
    assert li.list_loras("nope", blocks) == []


# ---- B6 parentheses escaped


# ---- B7 underscores in training tags

def test_underscores_and_emoticons(tmp_path):
    freq = {"blonde_hair": 10, "^_^": 10, "o_o": 10, ">_<": 10, "saber_(fate)": 10}
    p = write_safetensors(tmp_path / "a.safetensors", tag_meta({"1_x": freq}, 10))
    assert set(li.read_lora(p)["header"]["tag_frequency"]) == {"blonde hair", "^_^", "o_o", ">_<", "saber (fate)"}


def test_lora_tags_stripped_from_training_tags(tmp_path):
    p = write_safetensors(tmp_path / "a.safetensors",
                          tag_meta({"1_x": {"<lora:x:1>": 10, "<lora:y:1> saber": 10, "z": 10}}, 10))
    assert set(li.read_lora(p)["header"]["tag_frequency"]) == {"saber", "z"}


# ---- B8 transliteration, suffix length

@pytest.mark.parametrize("model_name, expected", [
    ("Işıl Gümüşdağ", "IsilGumusdag"), ("İpek Çiçek", "IpekCicek"), ("Łucja Østergård", "LucjaOstergard"),
    ("Straße Đorđe", "StrasseDorde"), ("Ærøskøbing Œuvre", "AeroskobingOeuvre"),
])
def test_names_transliterated(tmp_path, model_name, expected):
    assert name_for(tmp_path, model_name) == expected


# ---- B9 case-sensitive use, aliases, duplicate stems

def test_list_loras_aliases_and_duplicates(tmp_path):
    root = tmp_path / "Lora"
    for rel in ("a/saber.safetensors", "b/saber.safetensors", "rin.safetensors", "Rin2.safetensors"):
        write_safetensors(root / rel, raw=b"")
    blocks = {"S": {"category": "C", "text": "<lora:saberAlias:1>"},
              "T": {"category": "C", "text": "<lora:saber:1>, <lora:RIN:1>"}}
    got = {e["path"]: e for e in li.list_loras(str(root), blocks, aliases={"saber": "saberAlias", "rin": "rin"})}
    assert got["a/saber.safetensors"]["used_by"] == ["S", "T"]
    assert got["a/saber.safetensors"]["used_via_alias"] == ["S"]
    assert got["a/saber.safetensors"]["duplicate_stem"] and got["b/saber.safetensors"]["duplicate_stem"]
    assert got["rin.safetensors"]["used_by"] == [] and not got["rin.safetensors"]["duplicate_stem"]
    entries = list(got.values())
    ids = [id(e[k]) for e in entries for k in ("used_by", "used_via_alias")]
    assert len(ids) == len(set(ids))


def test_duplicate_stem_note(lora):
    d = li.draft_block(li.read_lora(lora), "style", {}, duplicate_stem=True)
    assert "Another LoRA file has the same name; Forge loads only one of them." in d["notes"]


# ---- B10 category whole words

@pytest.mark.parametrize("kind, cats, expected", [
    ("concept", ["Exposed", "Exposed"], "PConcept"),
    ("style", ["Lifestyle"], "PStyle"),
    ("character", ["PCharacters", "Characterful"], "PCharacters"),
    ("concept", ["PPose", "my_poses"], "my_poses"),
    ("clothing", ["SummerOutfit"], "SummerOutfit"),
])
def test_category_whole_words(kind, cats, expected):
    blocks = {f"b{i}": {"category": c} for i, c in enumerate(cats)}
    assert li.choose_category(kind, blocks) == expected


def test_category_tie_is_case_insensitive():
    blocks = {"a": {"category": "bStyle"}, "b": {"category": "AStyle"}, "c": {"category": "a_style"}}
    assert li.choose_category("style", blocks) == "a_style"


# ---- B11 odd stems

@pytest.mark.parametrize("stem, word", [("", "empty"), ("a:b", "<, > or :"), ("a<b>", "<, > or :"),
                                        (" lead", "space"), ("trail ", "space")])
def test_odd_stems(stem, word):
    d = li.draft_block({"stem": stem}, "style", {})
    assert d["lora"] == ""
    assert any(n.startswith("LoRA field left empty") and word in n for n in d["notes"])


# ---- B12 ss_datasets

def test_ss_datasets_fallback(tmp_path):
    datasets = [{"tag_frequency": {"img": {"saber (fate)": 19, "blonde hair": 15}},
                 "subsets": [{"image_dir": "img", "img_count": 20, "num_repeats": 5}]},
                {"tag_frequency": {"more": {"saber (fate)": 20, "blonde_hair": 20}}, "subsets": [{"image_dir": "more"}]}]
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_datasets": json.dumps(datasets)})
    h = li.read_lora(p)["header"]
    assert h["tag_images"] == 40
    assert h["tag_frequency"]["saber (fate)"] == pytest.approx(39 / 40)
    assert li.classify(li.read_lora(p))[0] == "character"


@pytest.mark.parametrize("value", ["{bad", "[1, 2]", '{"a": 1}', DEEP], ids=["bad", "list", "obj", "deep"])
def test_ss_datasets_broken(tmp_path, value):
    p = write_safetensors(tmp_path / "a.safetensors", {"ss_datasets": value})
    h = li.read_lora(p)["header"]
    assert h["ok"] and h["tag_frequency"] == {} and h["tag_reason"] == "no ss_tag_frequency"


# ================================================================ round 3: no sub-blocks, every trigger word kept

def text_for(tmp_path, words, activation=None, freq=None, kind="character"):
    return li.draft_block(char_lora(tmp_path, words, activation, freq), kind, {})


@pytest.mark.parametrize("kind", li.KINDS)
def test_no_subs_every_entry_one_line(tmp_path, kind):
    words = ["saber", "armor, blue dress", "swimsuit, sun hat"]
    d = text_for(tmp_path, words, kind=kind)
    assert d["subs"] == []
    assert d["text"] == "saber,\narmor, blue dress,\nswimsuit, sun hat"


def test_user_activation_text_first_then_all_trained_words(tmp_path):
    d = text_for(tmp_path, ["saber", "armor"], activation="my saber, <lora:other:1>, my saber")
    assert d["text"] == "my saber,\nsaber,\narmor"


def test_auto_activation_text_is_not_repeated(tmp_path):
    words = ["saber", "armor, blue dress", "swimsuit"]
    d = text_for(tmp_path, words, activation=", ".join(words))
    assert d["text"] == "saber,\narmor, blue dress,\nswimsuit"


def test_only_exact_repeats_removed_and_empty_lines_dropped(tmp_path):
    words = ["saber, blonde hair", "blonde hair, armor, blonde_hair", "saber", "Blonde Hair, long blonde hair",
             "saber \\(fate\\)", "saber (fate), red bow"]
    d = text_for(tmp_path, words, freq={"blonde hair": 10, "green eyes": 10, "x (y)": 10})
    assert d["text"] == ("saber, blonde hair,\narmor,\nlong blonde hair,\n"
                         "saber \\(fate\\),\nred bow")   # no tag-frequency additions when triggers exist


def test_text_never_loses_a_trigger_tag(tmp_path):
    words = ["a, b", "c (d), (e:1.2)", "b, f || g", "h\ni"]
    d = text_for(tmp_path, words)
    for tag in ("a", "b", "c \\(d\\)", "(e:1.2)", "f", "g", "h", "i"):
        assert tag in d["text"].replace(",\n", ", ").split(", ")


@pytest.mark.parametrize("activation", ["<lora:x:0.8>", " , ,", "|| ||"])
def test_empty_activation_text_counts_as_missing(tmp_path, activation):
    assert text_for(tmp_path, ["saber", "armor"], activation=activation)["text"] == "saber,\narmor"


def test_trained_word_entry_without_tags_is_skipped(tmp_path):
    assert text_for(tmp_path, ["<lora:x:1>", "saber", "armor"])["text"] == "saber,\narmor"


def test_non_string_trained_words_from_civitai_file(lora):
    lora.with_name(lora.stem + ".civitai.info").write_text(
        json.dumps({"model": {"tags": ["character"]}, "trainedWords": [1, {"a": 1}, "saber", None, "armor"]}),
        "utf-8")
    assert li.draft_block(li.read_lora(lora), "character", {})["text"] == "saber,\narmor"


def test_double_bar_separator(tmp_path):
    assert text_for(tmp_path, ["saber || blonde hair, || armor"])["text"] == "saber, blonde hair, armor"


def test_fallback_from_training_tags_only_without_triggers(tmp_path):
    freq = {"saber (fate)": 10, "blonde_hair": 9, "green eyes": 7, "armor": 10}
    d = text_for(tmp_path, [], freq=freq)
    assert d["text"] == "saber \\(fate\\), blonde hair, green eyes"
    assert any("guessed from the training tags" in n for n in d["notes"])
    assert text_for(tmp_path, [], freq=freq, kind="style")["text"] == "saber \\(fate\\)"
    d = text_for(tmp_path, ["x"], freq=freq)
    assert d["text"] == "x" and not any("guessed" in n for n in d["notes"])


def test_no_trigger_and_no_tags_note(tmp_path):
    d = text_for(tmp_path, [])
    assert d["text"] == "" and any("write the Text yourself" in n for n in d["notes"])


# ---- escaping: trigger words (name (series) only) vs training tags (all)

@pytest.mark.parametrize("tag, expected", [
    ("saber (fate)", "saber \\(fate\\)"),
    ("florence nightingale (trick or treatment) (fate)", "florence nightingale \\(trick or treatment\\) \\(fate\\)"),
    ("Ankha_(Animal Crossing)", "Ankha_\\(Animal Crossing\\)"),
    ("already \\(escaped\\) (b)", "already \\(escaped\\) \\(b\\)"),
    ("(saber (fate):1.2)", "(saber \\(fate\\):1.2)"),
    ("(masterpiece:1.2)", "(masterpiece:1.2)"),
    ("(masterpiece)", "(masterpiece)"),
    ("x (y:0.8)", "x (y:0.8)"),
    ("(masterpiece:1.2) (x)", "(masterpiece:1.2) (x)"),
])
def test_escape_trigger(tag, expected):
    assert li._escape_trigger(tag) == expected


def test_emphasis_group_spanning_commas_kept(tmp_path):
    d = text_for(tmp_path, ["TRexStyle, (anime coloring, anime screencap), shiny skin, saber (fate)"], kind="style")
    assert d["text"] == "TRexStyle, (anime coloring, anime screencap), shiny skin, saber \\(fate\\)"


def test_training_tags_fully_escaped(tmp_path):
    d = text_for(tmp_path, [], freq={"(odd) name": 10, "blonde hair": 10})
    assert d["text"].startswith("\\(odd\\) name")


def test_unique_suffix_stays_within_length(tmp_path):
    long = "A" * li.NAME_LEN
    name = name_for(tmp_path, long, blocks={long: {}})
    assert name == "A" * (li.NAME_LEN - 2) + "_2" and len(name) == li.NAME_LEN


# ---- multi-line block text through the real parser

ML_BLOCKS = {
    "saber": {"category": "PCharacter", "text": "saber \\(fate\\)\narmor, blue dress\nswimsuit",
              "lora": "<lora:saber_v2:0.8>"},
}


def test_multiline_block_expands_cleanly():
    import random
    out = parser.expand("1girl, ~saber, smile", ML_BLOCKS, random.Random(0))
    assert out == "1girl, saber \\(fate\\)\narmor, blue dress\nswimsuit, <lora:saber_v2:0.8>, smile"
    assert ", \n" not in out and "\n," not in out
    out = parser.expand("1girl, %PCharacter, smile", ML_BLOCKS, random.Random(0), lora=False)
    assert out == "1girl, saber \\(fate\\)\narmor, blue dress\nswimsuit, smile"


def test_multiline_block_with_chance_and_bans_path():
    import random
    blocks = dict(ML_BLOCKS, other={"category": "X", "text": "y", "bans": ["~saber"]})
    for seed in range(20):
        out = parser.expand("a, %PCharacter?50\nb, ~saber", blocks, random.Random(seed))
        lines = out.split("\n")
        assert "armor, blue dress" in lines and "swimsuit, <lora:saber_v2:0.8>" in lines
        assert ", ," not in out and not any(line.strip() in ("", ",") for line in lines)
