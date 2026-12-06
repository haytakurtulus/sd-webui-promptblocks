"""LoRA draft inbox (design notes section 47, step 3): the pure module pb_core.lora_inbox.

Storage (missing, broken -> broken copy kept, atomic), scan rules, the first-scan choice, dismiss / dismiss all
shown / restore, the count of the notice, ordering, tiles and texts; nothing raises on broken input.
Everything in tmp_path: storage.DATA_FILE / THUMB_DIR and the injected LoRA folder are moved there."""

import json
import os
import pathlib
import struct

import pytest
from PIL import Image

from pb_core import lora_draft, lora_inbox as li, lora_info, storage

EXT_ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(storage, "DATA_FILE", str(data / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(data / "thumbs"))
    monkeypatch.setattr(lora_draft, "_SOURCE", {"root": None, "aliases": None})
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
def root(tmp_path):
    r = tmp_path / "Lora"
    p = write_lora(r / "chars" / "hero.safetensors")
    write_info(p, {"model": {"name": "Hero", "tags": ["character"]}, "trainedWords": ["hero, red hair"]})
    Image.new("RGB", (60, 90), (20, 200, 40)).save(p.with_name("hero.preview.png"))
    write_info(write_lora(r / "style_ink.safetensors", {"ss_output_name": "InkAlias"}))
    write_info(write_lora(r / "used_stem.safetensors"))
    write_lora(r / "noinfo.safetensors")
    return r


def listing(root, blocks=None, aliases=None):
    return lora_info.list_loras(str(root), blocks or {}, aliases or {})


def done(entries=None):
    return {"version": 1, "baseline_done": True, "entries": entries or {}}


BLOCKS_USING = {"u": {"category": "C", "text": "x", "lora": "<lora:used_stem:1>"}}


# ---------------------------------------------------------------- storage

def test_file_follows_data_file(scratch):
    assert li.inbox_file() == str(scratch / "lora_drafts.json")


def test_load_missing_is_empty():
    assert li.load() == {"version": 1, "baseline_done": False, "entries": {}}


@pytest.mark.parametrize("raw", [b"{not json", b"[1, 2]", b'"text"', b'{"entries": []}', b"\xff\xfe\x00",
                                 b"", b'{"entries": {"a": 1}}'])
def test_load_broken_is_empty_or_cleaned(scratch, raw):
    (scratch / "lora_drafts.json").write_bytes(raw)
    store = li.load()
    assert store["entries"] == {} and store["baseline_done"] is False


def test_normalize_drops_bad_entries():
    store = li.normalize({"baseline_done": 1, "entries": {
        "ok.safetensors": {"state": "waiting", "seen": "2026-01-01T00:00:00"},
        "noseen.safetensors": {"state": "dismissed"},
        "badstate.safetensors": {"state": "done"},
        "": {"state": "waiting"},
        "notdict.safetensors": "waiting",
        "seen_int.safetensors": {"state": "ignored", "seen": 5},
    }})
    assert store["baseline_done"] is False  # only true counts
    assert store["entries"] == {"ok.safetensors": {"state": "waiting", "seen": "2026-01-01T00:00:00"},
                                "noseen.safetensors": {"state": "dismissed", "seen": ""},
                                "seen_int.safetensors": {"state": "ignored", "seen": ""}}


def test_save_roundtrip_and_no_tmp_left(scratch):
    store = done({"a.safetensors": {"state": "waiting", "seen": "x"}})
    assert li.save(store) is None
    assert li.load() == store
    assert not [p for p in scratch.iterdir() if p.name.endswith(".tmp")]
    assert json.loads((scratch / "lora_drafts.json").read_text(encoding="utf-8"))["version"] == 1


def test_save_keeps_broken_copy(scratch, monkeypatch):
    import datetime
    monkeypatch.setattr(storage, "_now", lambda: datetime.datetime(2026, 12, 6, 10, 0, 0))
    (scratch / "lora_drafts.json").write_bytes(b"{broken")
    assert li.save(done()) is None
    kept = scratch / "lora_drafts.broken-20261206-100000.json"
    assert kept.read_bytes() == b"{broken"
    assert li.load()["baseline_done"] is True
    # A valid file is not copied again.
    assert li.save(done()) is None
    assert len([p for p in scratch.iterdir() if p.name.startswith("lora_drafts.broken-")]) == 1
    # blocks.json is never touched by the inbox.
    assert not (scratch / "blocks.json").exists()


def test_save_is_atomic(scratch, monkeypatch):
    li.save(done({"a.safetensors": {"state": "waiting", "seen": "1"}}))
    before = (scratch / "lora_drafts.json").read_bytes()

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    err = li.save(done({"b.safetensors": {"state": "waiting", "seen": "2"}}))
    assert err and "lora_drafts.json" in err
    assert (scratch / "lora_drafts.json").read_bytes() == before


def test_save_never_raises_on_garbage(scratch):
    assert li.save(None) is None
    assert li.save("nonsense") is None
    assert li.load() == li.empty()


def test_blocks_broken_copy_unchanged(scratch, monkeypatch):
    # storage.keep_broken_copy is shared: blocks.json keeps its old name pattern.
    import datetime
    monkeypatch.setattr(storage, "_now", lambda: datetime.datetime(2026, 12, 6, 11, 0, 0))
    (scratch / "blocks.json").write_text("[]", encoding="utf-8")
    storage.save_blocks({})
    assert (scratch / "blocks.broken-20261206-110000.json").read_text(encoding="utf-8") == "[]"


# ---------------------------------------------------------------- scan

def test_scan_before_baseline_records_nothing(root):
    store, changed = li.scan(li.empty(), listing(root), folder_ok=True, now="t")
    assert store["entries"] == {} and changed is False and store["baseline_done"] is False


def test_scan_without_unclaimed_marks_baseline_done(root):
    blocks = {n: {"category": "C", "text": "x", "lora": "<lora:%s:1>" % n}
              for n in ("hero", "style_ink", "used_stem", "noinfo")}
    store, changed = li.scan(li.empty(), listing(root, blocks), folder_ok=True)
    assert store["baseline_done"] is True and changed is True and store["entries"] == {}
    # Not when the folder is missing / unknown.
    store, changed = li.scan(li.empty(), [], folder_ok=False)
    assert store["baseline_done"] is False and changed is False


def test_scan_new_unused_waiting_used_not_listed(root):
    lst = listing(root, BLOCKS_USING)
    store, changed = li.scan(done(), lst, now="2026-12-06T10:00:00")
    assert changed is True
    assert set(store["entries"]) == {"chars/hero.safetensors", "style_ink.safetensors", "noinfo.safetensors"}
    assert all(e == {"state": "waiting", "seen": "2026-12-06T10:00:00"} for e in store["entries"].values())
    # A second scan changes nothing.
    again, changed = li.scan(store, lst, now="later")
    assert again == store and changed is False


def test_used_via_alias_not_listed(root):
    blocks = {"ink": {"category": "S", "text": "<lora:InkAlias:0.5>"}}
    lst = listing(root, blocks, {"style_ink": "InkAlias"})
    store, _ = li.scan(done(), lst, now="t")
    assert "style_ink.safetensors" not in store["entries"]
    # Recorded earlier (e.g. aliases unknown at that scan): the view leaves it out while a block uses it.
    store = done({"style_ink.safetensors": {"state": "waiting", "seen": "t"}})
    v = li.view(store, lst, str(root))
    assert v["drafts"] == [] and v["noinfo"] == []


def test_dismissed_and_ignored_stay(root):
    store = done({"chars/hero.safetensors": {"state": "dismissed", "seen": "a"},
                  "noinfo.safetensors": {"state": "ignored", "seen": "a"}})
    new, _ = li.scan(store, listing(root), now="b")
    assert new["entries"]["chars/hero.safetensors"]["state"] == "dismissed"
    assert new["entries"]["noinfo.safetensors"]["state"] == "ignored"
    v = li.view(new, listing(root), str(root))
    assert "noinfo.safetensors" not in v["drafts"] + v["noinfo"] + v["dismissed"]  # ignored: never shown
    assert v["dismissed"] == ["chars/hero.safetensors"]


def test_deleted_file_drops_out(root):
    store, _ = li.scan(done(), listing(root), now="t")
    (root / "style_ink.safetensors").unlink()
    v = li.view(store, listing(root), str(root))
    assert "style_ink.safetensors" not in v["drafts"]
    assert "style_ink.safetensors" in store["entries"]  # entry kept, harmless
    assert li.count(store, {}, str(root))["count"] == 2  # hero + used_stem (noinfo is not counted)


def test_noinfo_group(root):
    store, _ = li.scan(done(), listing(root, BLOCKS_USING), now="t")
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    assert v["noinfo"] == ["noinfo.safetensors"]
    assert "noinfo.safetensors" not in v["drafts"]
    # The info file appears: the LoRA moves to the drafts on the next view.
    write_info(root / "noinfo.safetensors")
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    assert "noinfo.safetensors" in v["drafts"] and v["noinfo"] == []


def test_saved_draft_leaves_and_comes_back(root):
    store, _ = li.scan(done(), listing(root), now="t")
    blocks = {"Hero": {"category": "PCharacter", "text": "hero", "lora": "<lora:hero:1>"}}
    v = li.view(store, listing(root, blocks), str(root))
    assert "chars/hero.safetensors" not in v["drafts"]
    assert li.count(store, blocks, str(root))["count"] == 2
    v = li.view(store, listing(root), str(root))  # block deleted: waiting again
    assert "chars/hero.safetensors" in v["drafts"]


# ---------------------------------------------------------------- first scan

def test_view_before_baseline_asks(root):
    v = li.view(li.empty(), listing(root, BLOCKS_USING), str(root))
    assert v["baseline_needed"] is True and v["unclaimed"] == 3
    assert v["drafts"] == v["noinfo"] == v["dismissed"] == []


def test_baseline_add_all(root):
    store, n, changed = li.choose_baseline(li.empty(), listing(root, BLOCKS_USING), True, now="t0")
    assert (n, changed, store["baseline_done"]) == (3, True, True)
    assert {e["state"] for e in store["entries"].values()} == {"waiting"}
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    assert v["baseline_needed"] is False
    assert v["drafts"] == ["chars/hero.safetensors", "style_ink.safetensors"] and v["noinfo"] == ["noinfo.safetensors"]


def test_baseline_only_new(root):
    store, n, changed = li.choose_baseline(li.empty(), listing(root, BLOCKS_USING), False, now="t0")
    assert (n, changed) == (3, True)
    assert {e["state"] for e in store["entries"].values()} == {"ignored"}
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    assert v["drafts"] == v["noinfo"] == v["dismissed"] == [] and v["baseline_needed"] is False
    # A LoRA added afterwards becomes a draft.
    write_info(write_lora(root / "later.safetensors"))
    store, changed = li.scan(store, listing(root, BLOCKS_USING), now="t1")
    assert changed and store["entries"]["later.safetensors"]["state"] == "waiting"
    assert li.view(store, listing(root, BLOCKS_USING), str(root))["drafts"] == ["later.safetensors"]


def test_baseline_asked_once(root):
    store, _, _ = li.choose_baseline(li.empty(), listing(root), False, now="t0")
    again, n, changed = li.choose_baseline(store, listing(root), True, now="t1")
    assert (n, changed) == (0, False) and again == store


# ---------------------------------------------------------------- dismiss / restore

def test_dismiss_restore(root):
    store, _ = li.scan(done(), listing(root, BLOCKS_USING), now="t")
    store, n = li.dismiss(store, "chars/hero.safetensors")
    assert n == 1 and store["entries"]["chars/hero.safetensors"]["state"] == "dismissed"
    store2, n = li.dismiss(store, "chars/hero.safetensors")  # not waiting any more
    assert n == 0 and store2 == store
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    assert v["dismissed"] == ["chars/hero.safetensors"] and "chars/hero.safetensors" not in v["drafts"]
    store, ok = li.restore(store, "chars/hero.safetensors")
    assert ok and store["entries"]["chars/hero.safetensors"] == {"state": "waiting", "seen": "t"}
    _, ok = li.restore(store, "chars/hero.safetensors")
    assert ok is False
    _, ok = li.restore(store, "unknown.safetensors")
    assert ok is False


def test_dismiss_all_shown(root):
    store, _ = li.scan(done(), listing(root, BLOCKS_USING), now="t")
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    shown = v["drafts"] + v["noinfo"]
    store, n = li.dismiss(store, shown + ["not-there.safetensors", None, 5])
    assert n == 3
    v = li.view(store, listing(root, BLOCKS_USING), str(root))
    assert v["drafts"] == v["noinfo"] == [] and len(v["dismissed"]) == 3


def test_dismiss_leaves_ignored(root):
    store = done({"noinfo.safetensors": {"state": "ignored", "seen": ""}})
    store, n = li.dismiss(store, ["noinfo.safetensors"])
    assert n == 0 and store["entries"]["noinfo.safetensors"]["state"] == "ignored"


# ---------------------------------------------------------------- count and ordering

def test_count(root):
    assert li.count(li.empty(), {}, None) == {"count": 0, "baseline_needed": False}
    assert li.count(li.empty(), {}, str(root / "missing")) == {"count": 0, "baseline_needed": False}
    assert li.count(li.empty(), {}, str(root)) == {"count": 0, "baseline_needed": True}
    store, _ = li.scan(done(), listing(root), now="t")
    # hero, style_ink, used_stem have info; noinfo has none (Q1 a: not counted).
    assert li.count(store, {}, str(root)) == {"count": 3, "baseline_needed": False}
    assert li.count(store, BLOCKS_USING, str(root))["count"] == 2
    ink = {"ink": {"category": "S", "text": "<lora:InkAlias:1>"}}
    assert li.count(store, ink, str(root), {"style_ink": "InkAlias"})["count"] == 2
    store, _ = li.dismiss(store, "chars/hero.safetensors")
    assert li.count(store, {}, str(root))["count"] == 2


def test_count_now_reads_files(root, scratch):
    li.save(li.scan(done(), listing(root), now="t")[0])
    (scratch / "blocks.json").write_text("{broken", encoding="utf-8")
    assert li.count_now(str(root)) == {"count": 3, "baseline_needed": False}


def test_count_opens_no_lora_file(root, monkeypatch):
    store, _ = li.scan(done(), listing(root), now="t")
    import builtins
    real_open = builtins.open

    def guarded(path, *a, **k):
        assert not str(path).endswith((".safetensors", ".civitai.info")), path
        return real_open(path, *a, **k)

    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(os, "walk", lambda *a, **k: pytest.fail("count walked the folder"))
    assert li.count(store, {}, str(root))["count"] == 3


def test_ordering_newest_first_then_path(root):
    for name in ("b_new", "a_new", "c_old"):
        write_info(write_lora(root / (name + ".safetensors")))
    store = done({"c_old.safetensors": {"state": "waiting", "seen": "2026-01-01T00:00:00"},
                  "b_new.safetensors": {"state": "waiting", "seen": "2026-12-06T10:00:00"},
                  "a_new.safetensors": {"state": "waiting", "seen": "2026-12-06T10:00:00"},
                  "style_ink.safetensors": {"state": "waiting", "seen": "2026-06-01T00:00:00"}})
    v = li.view(store, listing(root), str(root))
    assert v["drafts"] == ["a_new.safetensors", "b_new.safetensors", "style_ink.safetensors", "c_old.safetensors"]
    assert li.first_waiting(v) == "a_new.safetensors"
    assert li.first_waiting({"drafts": []}) is None and li.first_waiting(None) is None


def test_now_text_iso(monkeypatch):
    import datetime
    monkeypatch.setattr(li, "_now", lambda: datetime.datetime(2026, 12, 6, 9, 8, 7, 123))
    assert li.now_text() == "2026-12-06T09:08:07"
    store, _ = li.scan(done(), [{"path": "x.safetensors", "used_by": []}])
    assert store["entries"]["x.safetensors"]["seen"] == "2026-12-06T09:08:07"


# ---------------------------------------------------------------- broken input

@pytest.mark.parametrize("bad", [None, 5, "x", [], {"entries": None}, {"baseline_done": True, "entries": [1]}])
def test_never_raises_on_broken_input(bad, root):
    for lst in (bad, [None, 1, {"path": 3}, {"path": "", "used_by": []}, {"path": "a", "used_by": "x"}]):
        li.scan(bad, lst)
        li.choose_baseline(bad, lst, True)
        li.view(bad, lst, bad)
        li.view(bad, lst, str(root))
        li.dismiss(bad, bad)
        li.restore(bad, bad)
        li.count(bad, bad, bad)
        li.count(bad, bad, str(root), bad)
        li.unclaimed(lst)
        li.has_info(bad, bad)
        li.build_tiles(bad, bad, bad)
        li.note_html(bad, bad, bad)
    li.question_html(bad)


# ---------------------------------------------------------------- tiles and texts

def test_build_tiles(root, tmp_path):
    folder = tmp_path / "tiles"
    old = folder / "lora_0000.webp"
    folder.mkdir()
    old.write_bytes(b"x")
    tiles = li.build_tiles({"drafts": ["chars/hero.safetensors", "../outside.safetensors", "gone.safetensors"],
                            "noinfo": ["noinfo.safetensors"]}, str(root), {}, str(folder))
    hero = tiles["drafts"][0]
    assert [t["rel"] for t in tiles["drafts"]] == ["chars/hero.safetensors", "gone.safetensors"]
    assert hero["name"] == "Hero" and hero["kind"] == "character" and hero["image"].endswith(".webp")
    with Image.open(hero["image"]) as im:
        assert max(im.size) <= li.TILE_SIZE and im.convert("RGB").getpixel((im.width // 2, im.height // 2))[1] > 150
    assert tiles["noinfo"][0]["image"].endswith(".png")  # initials tile
    assert not old.exists()  # stale preview tile removed
    # Cached and stable: a second build gives the same file.
    again = li.build_tiles({"drafts": ["chars/hero.safetensors"]}, str(root), {}, str(folder))
    assert again["drafts"][0]["image"] == hero["image"]


def test_build_tiles_limit(root, tmp_path):
    tiles = li.build_tiles({"drafts": ["chars/hero.safetensors", "style_ink.safetensors"]}, str(root), {},
                           str(tmp_path / "t"), limit=1)
    assert len(tiles["drafts"]) == 1


def test_texts_escape_names():
    rel = "<i>x</i> & 'q'.safetensors"
    tiles = {"drafts": [{"rel": rel, "name": "X", "kind": "style", "image": "a"}], "noinfo": [], "dismissed": []}
    v = {"drafts": [rel], "noinfo": [], "dismissed": []}
    note = li.note_html(v, tiles, 1)
    assert "<i>" not in note and 'data-pb-inbox-count="1"' in note
    assert "1 draft waiting" in note
    tips = json.loads(__import__("html").unescape(note.split('data-pb-inbox-tips="')[1].split('"')[0]))
    assert tips["drafts"] == [rel + "\nKind: style"]
    assert "No drafts waiting" in li.note_html({"drafts": [], "noinfo": ["a"], "dismissed": []}, {}, 0)
    assert "1 LoRA waiting for info" in li.note_html({"drafts": [], "noinfo": ["a"], "dismissed": []}, {}, 0)
    assert li.question_html(29).count("29 LoRAs have no block yet") == 1
    assert "1 LoRA has no block yet" in li.question_html(1)
    msg = li.dismiss_message("a`b.safetensors", 1)
    assert "`a'b.safetensors`" in msg
    assert li.restore_message("", False).startswith("⚠")
    assert li.gallery_label("noinfo", 2) == "Waiting for info (2)"
    assert li.baseline_message(True, 3) == "3 LoRAs added to the drafts."


# ---------------------------------------------------------------- current() (the tab's values)

def test_current_without_folder_writes_nothing(scratch):
    data = li.current(scan_now=True)
    assert data["root"] is None and data["baseline_needed"] is False and data["error"] is None
    assert not (scratch / "lora_drafts.json").exists()


def test_current_scan_and_question(root, scratch):
    lora_draft.set_source(str(root), {})
    data = li.current(scan_now=True)
    assert data["baseline_needed"] is True and data["unclaimed"] == 4
    assert not (scratch / "lora_drafts.json").exists()  # nothing to write before the answer
    li.save(li.choose_baseline(li.load(), listing(root), True, now="2000-01-01T00:00:00")[0])
    write_lora(root / "new_one.safetensors")
    data = li.current(scan_now=True)
    assert data["baseline_needed"] is False
    assert "new_one.safetensors" in li.load()["entries"]
    assert [t["rel"] for t in data["tiles"]["noinfo"]] == ["new_one.safetensors", "noinfo.safetensors"]
    assert data["tiles"]["dismissed"] == []
    # Tiles go to the tile cache below the data folder, never into the LoRA folder.
    assert all(str(scratch) in t["image"] for t in data["tiles"]["drafts"] + data["tiles"]["noinfo"])
    assert sorted(p.name for p in root.iterdir()) == sorted(
        ["chars", "style_ink.safetensors", "style_ink.civitai.info", "used_stem.safetensors",
         "used_stem.civitai.info", "noinfo.safetensors", "new_one.safetensors"])


def test_current_broken_blocks_json(root, scratch):
    lora_draft.set_source(str(root), {})
    (scratch / "blocks.json").write_text("{broken", encoding="utf-8")
    data = li.current(scan_now=True)
    assert data["error"] and data["baseline_needed"] is False


def test_gitignore_covers_inbox_file():
    lines = (EXT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/lora_drafts.json" in lines and "data/lora_drafts.broken-*.json" in lines


# ---------------------------------------------------------------- slim tile cache

def test_tile_cache_keeps_only_small_values(root):
    big = root / "big.safetensors"
    tags = {"tag_%d" % i: 3 for i in range(3000)}
    write_lora(big, {"ss_tag_frequency": json.dumps({"10_x": tags}), "ss_num_train_images": "10"})
    write_info(big, {"model": {"name": "Big One", "tags": ["style"]}, "trainedWords": ["w%d" % i for i in range(500)]})
    t = li.read_tile_info(str(big))
    assert t == {"kind": "style", "stem": "big", "title": "Big One", "preview": None}
    key, cached = li._INFO_CACHE[str(big)]
    assert set(cached) == {"kind", "stem", "title", "preview"}
    assert all(v is None or isinstance(v, str) for v in cached.values())
    assert len(json.dumps(cached)) < 300
    # The caller's copy can be changed without touching the cache.
    t["kind"] = "x"
    assert li.read_tile_info(str(big))["kind"] == "style"


def test_tile_info_cache_follows_file_changes(root):
    p = root / "chars" / "hero.safetensors"
    first = li.read_tile_info(str(p))
    assert first["title"] == "Hero" and first["kind"] == "character" and first["preview"].endswith("hero.preview.png")
    write_info(p, {"model": {"name": "Hero Renamed Longer", "tags": ["style"]}})
    second = li.read_tile_info(str(p))
    assert second["title"] == "Hero Renamed Longer" and second["kind"] == "style"


def test_tile_info_never_raises():
    for bad in (None, 5, "", "\0", "/no/such/file.safetensors"):
        t = li.read_tile_info(bad)
        assert set(t) == {"kind", "stem", "title", "preview"}
    assert li.tile_name(None, None) == "LoraBlock"
    assert li.tile_name({"stem": "hero", "title": ""}, {"Hero": {}}) == "Hero_2"


# ---------------------------------------------------------------- ask the first-scan question again (step 3b)

def test_ask_again_removes_only_ignored(root):
    store = done({"a.safetensors": {"state": "ignored", "seen": "1"},
                  "b.safetensors": {"state": "waiting", "seen": "2"},
                  "c.safetensors": {"state": "dismissed", "seen": "3"},
                  "d.safetensors": {"state": "ignored", "seen": "4"}})
    new, n, changed = li.ask_again(store)
    assert (n, changed) == (2, True)
    assert new["baseline_done"] is False
    assert new["entries"] == {"b.safetensors": {"state": "waiting", "seen": "2"},
                              "c.safetensors": {"state": "dismissed", "seen": "3"}}
    assert store["entries"]["a.safetensors"]["state"] == "ignored"  # the input is not changed


def test_ask_again_noop_without_ignored():
    store = done({"b.safetensors": {"state": "waiting", "seen": "2"}})
    new, n, changed = li.ask_again(store)
    assert (n, changed) == (0, False) and new == store
    new, n, changed = li.ask_again(li.empty())
    assert (n, changed, new) == (0, False, li.empty())


@pytest.mark.parametrize("bad", [None, 5, "x", [], {"entries": None}, {"baseline_done": True, "entries": [1]},
                                 {"baseline_done": True, "entries": {"a": {"state": "ignored"}, 3: "x"}}])
def test_ask_again_never_raises(bad):
    store, n, changed = li.ask_again(bad)
    assert isinstance(store, dict) and isinstance(n, int) and isinstance(changed, bool)


def test_ask_again_full_cycle(root):
    lst = listing(root, BLOCKS_USING)  # unclaimed: hero, style_ink, noinfo
    store, _, _ = li.choose_baseline(li.empty(), lst, False, now="t0")
    assert li.view(store, lst, str(root))["ignored"] == 3
    # A LoRA dismissed / waiting before asking again stays as it is and is not asked about.
    write_info(write_lora(root / "later.safetensors"))
    lst = listing(root, BLOCKS_USING)
    store, _ = li.scan(store, lst, now="t1")
    store, _ = li.dismiss(store, "later.safetensors")
    store, n, changed = li.ask_again(store)
    assert (n, changed) == (3, True)
    v = li.view(store, lst, str(root))
    assert v["baseline_needed"] is True and v["unclaimed"] == 3 and v["ignored"] == 0
    # A scan does not auto-answer while there is something to ask.
    again, changed = li.scan(store, lst, folder_ok=True)
    assert changed is False and again["baseline_done"] is False
    store, n, _ = li.choose_baseline(store, lst, True, now="t2")
    assert n == 3 and store["entries"]["later.safetensors"]["state"] == "dismissed"
    v = li.view(store, lst, str(root))
    assert v["drafts"] == ["chars/hero.safetensors", "style_ink.safetensors"] and v["noinfo"] == ["noinfo.safetensors"]
    assert v["dismissed"] == ["later.safetensors"]
    assert li.count(store, BLOCKS_USING, str(root))["count"] == 2


def test_ask_again_with_nothing_left_to_ask(root):
    # The ignored LoRAs are all used by blocks now: the next scan answers the question by itself.
    lst = listing(root, BLOCKS_USING)
    store, _, _ = li.choose_baseline(li.empty(), lst, False, now="t0")
    store, _, _ = li.ask_again(store)
    blocks = dict(BLOCKS_USING, **{n: {"category": "C", "text": "x", "lora": "<lora:%s:1>" % n}
                                   for n in ("hero", "style_ink", "noinfo")})
    store, changed = li.scan(store, listing(root, blocks), folder_ok=True)
    assert changed and store["baseline_done"] is True


def test_ask_again_texts():
    assert "21 LoRAs no longer left out" in li.ask_again_message(21)
    assert li.ask_again_message(0).startswith("⚠")
