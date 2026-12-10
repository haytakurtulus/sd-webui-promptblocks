"""Several LoRA folders (design notes section 51, Forge Neo `--lora-dirs`): lora_draft.forge_roots / clean_roots /
source_roots, the merged listing, reading files from the right folder, the inbox over several folders.
Fake LoRA files in tmp_path only; storage.DATA_FILE is moved there; no test touches models/ or data/."""

import json
import os
import struct
import types

import pytest
from PIL import Image

from pb_core import lora_draft as ld, lora_inbox as li, lora_info, storage


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(storage, "DATA_FILE", str(data / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(data / "thumbs"))
    monkeypatch.setattr(ld, "_SOURCE", {"root": None, "aliases": None})
    monkeypatch.setattr(li, "_INFO_CACHE", {})
    return data


def write_lora(path, metadata=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {"w": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}
    if metadata is not None:
        header["__metadata__"] = metadata
    data = json.dumps(header).encode("utf-8")
    path.write_bytes(struct.pack("<Q", len(data)) + data + b"\x00\x00")
    return path


def write_info(path, data=None):
    side = path.with_name(path.stem + ".civitai.info")
    side.write_text(json.dumps(data if data is not None else {"model": {"name": path.stem}}), encoding="utf-8")
    return side


@pytest.fixture
def empty(tmp_path):
    e = tmp_path / "NeoLora"
    e.mkdir()
    return e


@pytest.fixture
def full(tmp_path):
    r = tmp_path / "ForgeLora"
    p = write_lora(r / "chars" / "hero.safetensors")
    write_info(p, {"model": {"name": "Hero", "tags": ["character"]}, "trainedWords": ["hero, red hair"]})
    Image.new("RGB", (60, 90), (20, 200, 40)).save(p.with_name("hero.preview.png"))
    write_info(write_lora(r / "style_ink.safetensors"))
    write_lora(r / "noinfo.safetensors")
    return r


def done(entries=None):
    return {"version": 1, "baseline_done": True, "entries": entries or {}}


def inside(path, folder):
    return os.path.commonpath([os.path.abspath(str(folder)), os.path.abspath(path)]) == os.path.abspath(str(folder))


# ---------------------------------------------------------------- folders from Forge (acceptance 6)

def test_forge_without_lora_dirs_is_one_folder():
    assert ld.forge_roots(types.SimpleNamespace(lora_dir="C:/F/models/Lora")) == ["C:/F/models/Lora"]


def test_forge_neo_lora_dirs_in_order():
    opts = types.SimpleNamespace(lora_dir="A", lora_dirs=["B", "C"])
    assert ld.forge_roots(opts) == ["A", "B", "C"]
    assert ld.forge_roots(types.SimpleNamespace(lora_dir="A", lora_dirs=None)) == ["A"]
    assert ld.forge_roots(object()) == [None]


def test_forge_without_lora_dirs_source_is_one_folder(full):
    ld.set_source(lambda: ld.forge_roots(types.SimpleNamespace(lora_dir=str(full))))
    assert ld.source_roots() == [str(full)] and ld.source_root() == str(full)


# ---------------------------------------------------------------- cleaning

def test_clean_roots_order_duplicates_missing(empty, full, tmp_path):
    missing = str(tmp_path / "nope")
    same = os.path.join(str(full), "chars", "..")  # same folder, other spelling
    roots = ld.clean_roots([None, 5, "", "a\0b", str(empty), missing, same, str(full), str(full).upper()])
    assert roots == [str(empty), same]
    assert ld.clean_roots(str(full)) == [str(full)]
    assert ld.clean_roots(full) == [str(full)]  # PathLike


def test_clean_roots_all_missing_keeps_them(tmp_path):
    # One missing folder behaves as before section 51 (named in the placeholder, nothing listed).
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    assert ld.clean_roots(a) == [a]
    assert ld.clean_roots([a, b, a]) == [a, b]
    ld.set_source(a)
    assert ld.current_choices({}) == []
    assert "No LoRA files" in ld.preview_placeholder(ld.source_roots(), 0)


def test_source_list_and_callable(empty, full):
    ld.set_source([str(empty), str(full)])
    assert ld.source_roots() == [str(empty), str(full)] and ld.source_root() == str(empty)
    ld.set_source(lambda: (empty, full))
    assert ld.source_roots() == [str(empty), str(full)]
    ld.set_source(lambda: 1 / 0)
    assert ld.source_roots() == [] and ld.source_root() is None


def test_placeholder_names_every_folder(empty, full):
    text = ld.preview_placeholder([str(empty), str(full)], 0)
    assert str(empty) in text and str(full) in text and "; " in text
    assert ld.preview_placeholder([], 0) == ld.preview_placeholder(None, 0)
    assert ld.NO_FOLDER in ld.preview_placeholder([], 0)


# ---------------------------------------------------------------- one folder unchanged (acceptance 1)

def test_one_folder_listing_unchanged(full):
    ld.set_source(str(full))
    entries = ld.list_entries({})
    plain = lora_info.list_loras(str(full), {}, {})
    assert [{k: v for k, v in e.items() if k != "root"} for e in entries] == plain
    assert all(e["root"] == str(full) for e in entries)
    assert ld.preview_placeholder(str(full), 0) == ld.preview_placeholder([str(full)], 0)


# ---------------------------------------------------------------- [empty, full] (acceptance 2)

def test_choices_preview_put_read_second_folder(empty, full):
    ld.set_source([str(empty), str(full)])
    assert [v for _, v in ld.current_choices({})] == ["chars/hero.safetensors", "noinfo.safetensors",
                                                     "style_ink.safetensors"]
    r = ld.read_draft("chars/hero.safetensors", {})
    assert r["ok"] and inside(r["path"], full) and r["draft"]["name"] == "Hero"
    assert r["draft"]["thumb_source"] and inside(r["draft"]["thumb_source"], full)
    assert ld.load_preview_image(r["draft"]["thumb_source"]) is not None


def test_inbox_over_two_folders(empty, full, scratch, tmp_path):
    ld.set_source([str(empty), str(full)], {})
    data = li.current(scan_now=True)
    assert data["roots"] == [str(empty), str(full)] and data["root"] == str(empty)
    assert data["baseline_needed"] is True and data["unclaimed"] == 3
    roots, listing = li.listing_now()
    assert roots == [str(empty), str(full)] and len(listing) == 3
    li.save(li.choose_baseline(li.load(), listing, True, now="2000-01-01T00:00:00")[0])
    write_info(write_lora(full / "new_one.safetensors"))
    data = li.current(scan_now=True)
    assert "new_one.safetensors" in li.load()["entries"]
    assert data["view"]["drafts"][0] == "new_one.safetensors"  # newest first: Open next
    assert li.first_waiting(data["view"]) == "new_one.safetensors"
    assert sorted(data["view"]["drafts"]) == ["chars/hero.safetensors", "new_one.safetensors",
                                              "style_ink.safetensors"]
    assert data["view"]["noinfo"] == ["noinfo.safetensors"]
    hero = next(t for t in data["tiles"]["drafts"] if t["rel"] == "chars/hero.safetensors")
    assert hero["name"] == "Hero" and hero["kind"] == "character" and hero["image"].endswith(".webp")
    assert li.count_now([str(empty), str(full)]) == {"count": 3, "baseline_needed": False}
    # Dismiss / restore.
    li.save(li.dismiss(li.load(), "chars/hero.safetensors")[0])
    data = li.current(show_dismissed=True)
    assert data["view"]["dismissed"] == ["chars/hero.safetensors"]
    assert [t["rel"] for t in data["tiles"]["dismissed"]] == ["chars/hero.safetensors"]
    assert li.count_now([str(empty), str(full)])["count"] == 2
    li.save(li.restore(li.load(), "chars/hero.safetensors")[0])
    assert "chars/hero.safetensors" in li.current()["view"]["drafts"]
    # Nothing is written into either LoRA folder.
    assert list(empty.iterdir()) == []


def test_count_any_folder_exists(empty, full, tmp_path):
    store = done({"style_ink.safetensors": {"state": "waiting", "seen": "t"}})
    assert li.count(store, {}, [str(tmp_path / "nope"), str(full)])["count"] == 1
    assert li.count(store, {}, [str(tmp_path / "nope")])["count"] == 0
    assert li.count(li.empty(), {}, [str(empty)]) == {"count": 0, "baseline_needed": True}


# ---------------------------------------------------------------- same path twice (acceptance 3)

def test_same_relative_path_listed_once_from_first(empty, full):
    first = write_lora(empty / "style_ink.safetensors")
    write_info(first, {"model": {"name": "FirstInk", "tags": ["style"]}})
    write_lora(empty / "other" / "hero.safetensors")  # same stem as chars/hero in the second folder
    ld.set_source([str(empty), str(full)])
    entries = ld.list_entries({})
    paths = [e["path"] for e in entries]
    assert paths.count("style_ink.safetensors") == 1
    ink = ld.find_entry(entries, "style_ink.safetensors")
    assert ink["root"] == str(empty)
    r = ld.read_draft("style_ink.safetensors", {})
    assert r["ok"] and inside(r["path"], empty) and r["draft"]["name"] == "FirstInk"
    # duplicate_stem is counted over the merged list (Forge loads one file per stem across all folders).
    dup = {e["path"]: e["duplicate_stem"] for e in entries}
    assert dup["other/hero.safetensors"] is True and dup["chars/hero.safetensors"] is True
    assert dup["noinfo.safetensors"] is False
    assert paths == sorted(paths, key=lambda p: (p.lower(), p))
    # A relative path without an entry (inbox key) resolves to the first folder that has it.
    assert inside(li.lora_file([str(empty), str(full)], "style_ink.safetensors"), empty)
    assert inside(li.lora_file([str(empty), str(full)], "noinfo.safetensors"), full)
    assert li.has_info([str(empty), str(full)], "chars/hero.safetensors")


# ---------------------------------------------------------------- path traversal (acceptance 4)

@pytest.mark.parametrize("rel", ["../x.safetensors", "a/../../x.safetensors", "../../x.safetensors", "..", ".", ""])
def test_traversal_refused_for_every_folder(empty, full, rel):
    roots = [str(empty), str(full)]
    for root in roots:
        assert ld.entry_file(root, {"path": rel}) is None
        assert ld.entry_path({"path": rel, "root": root}) is None
    assert li.lora_file(roots, rel) is None
    assert li.has_info(roots, rel) is False
    ld.set_source(roots)
    assert not ld.read_draft(rel, {})["ok"]


def test_read_draft_reads_only_listed_files(empty, full):
    # A file in the first folder next to it, but outside: "../ForgeLora/..." from NeoLora is not listed.
    ld.set_source([str(empty), str(full)])
    rel = "../ForgeLora/noinfo.safetensors"
    assert ld.entry_file(str(empty), {"path": rel}) is None  # leaves the first folder
    r = ld.read_draft(rel, {})
    assert not r["ok"] and r["path"] is None


# ---------------------------------------------------------------- old lora_drafts.json keys (acceptance 5)

def test_old_inbox_keys_still_match(empty, full, scratch):
    old = done({"chars/hero.safetensors": {"state": "waiting", "seen": "2026-12-06T10:00:00"},
                "noinfo.safetensors": {"state": "dismissed", "seen": "2026-12-06T10:00:00"}})
    (scratch / "lora_drafts.json").write_text(json.dumps(old), encoding="utf-8")
    ld.set_source([str(empty), str(full)], {})
    data = li.current(show_dismissed=True, scan_now=True)
    assert "chars/hero.safetensors" in data["view"]["drafts"]
    assert data["view"]["dismissed"] == ["noinfo.safetensors"]
    assert li.load()["entries"]["chars/hero.safetensors"]["seen"] == "2026-12-06T10:00:00"
