"""'Create from LoRA' in the management tab, step 2 (design notes section 47): the pure helpers of
pb_core.lora_draft (injection point, dropdown labels, draft -> form mapping, escaping, empty / broken drafts,
the preview image). Fake LoRA files in tmp_path only; no test touches models/ or data/."""

import base64
import html
import json
import os
import pathlib
import struct

import pytest
from PIL import Image

from pb_core import guard, lora_draft as ld
from pb_core import lora_info, parser, subrows

EXT_ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_source(monkeypatch):
    # The injection point is module state: every test starts without a folder and leaves none behind.
    monkeypatch.setattr(ld, "_SOURCE", {"root": None, "aliases": None})


def write_lora(path, metadata=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {"w": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}
    if metadata is not None:
        header["__metadata__"] = metadata
    data = json.dumps(header).encode("utf-8")
    path.write_bytes(struct.pack("<Q", len(data)) + data + b"\x00\x00")
    return path


def write_civitai(path, data):
    side = path.with_name(path.stem + ".civitai.info")
    side.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))
    return side


def write_preview(path, size=(64, 96), mode="RGB", color=(200, 30, 30)):
    img = Image.new(mode, size, color)
    target = path.with_name(path.stem + ".preview.png")
    img.save(target)
    return target


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "Lora"
    p = write_lora(r / "chars" / "saber_v2.safetensors", {"ss_output_name": "saberOut"})
    write_civitai(p, {"model": {"name": "Saber", "type": "LORA", "tags": ["character"]},
                      "trainedWords": ["saber (fate), blonde hair", "armor, gauntlets"], "baseModel": "Illustrious"})
    write_preview(p)
    write_lora(r / "style_ink.safetensors")
    write_lora(r / "a" / "twin.safetensors")
    write_lora(r / "b" / "twin.safetensors")
    return r


BLOCKS = {
    "Saber": {"category": "PCharacter", "text": "saber", "lora": "<lora:saber_v2:0.8>"},
    "Ink": {"category": "PStyle", "text": "ink, <lora:InkAlias:1>"},
}


# ---------------------------------------------------------------- injection point

def test_source_defaults_to_nothing():
    assert ld.source_root() is None and ld.source_aliases() == {}


def test_source_values_and_callables(tmp_path):
    ld.set_source(str(tmp_path), {"a": "b"})
    assert ld.source_root() == str(tmp_path) and ld.source_aliases() == {"a": "b"}
    calls = []
    ld.set_source(lambda: calls.append(1) or tmp_path, lambda: {"x": "y", 1: "z", "q": None})
    assert ld.source_root() == str(tmp_path)  # PathLike accepted, read at call time
    assert ld.source_aliases() == {"x": "y"}  # only string pairs
    assert calls == [1]


@pytest.mark.parametrize("bad", [lambda: 1 / 0, 5, "", "a\0b", [5, None, "", "a\0b"], object()])
def test_source_broken_root_is_none(bad):
    ld.set_source(bad, lambda: 1 / 0)
    assert ld.source_root() is None and ld.source_aliases() == {}
    assert ld.current_choices({}) == []


# ---------------------------------------------------------------- dropdown labels

@pytest.mark.parametrize("entry, label", [
    ({"path": "a.safetensors", "used_by": [], "used_via_alias": [], "duplicate_stem": False}, "a.safetensors"),
    ({"path": "a.safetensors", "used_by": ["X"], "used_via_alias": [], "duplicate_stem": False},
     "a.safetensors (used)"),
    ({"path": "a.safetensors", "used_by": ["X"], "used_via_alias": ["X"], "duplicate_stem": False},
     "a.safetensors (used via alias)"),
    # one block by stem, one only by alias: "used" (the stem is used)
    ({"path": "a.safetensors", "used_by": ["X", "Y"], "used_via_alias": ["Y"], "duplicate_stem": False},
     "a.safetensors (used)"),
    ({"path": "d/a.safetensors", "used_by": [], "used_via_alias": [], "duplicate_stem": True},
     "d/a.safetensors (same name twice)"),
    ({"path": "d/a.safetensors", "used_by": ["X"], "used_via_alias": [], "duplicate_stem": True},
     "d/a.safetensors (used) (same name twice)"),
])
def test_choice_label(entry, label):
    assert ld.choice_label(entry) == label


@pytest.mark.parametrize("entry", [None, {}, {"path": 5}, {"path": "x", "used_by": "Y", "duplicate_stem": 1}, []])
def test_choice_label_broken_entry(entry):
    assert isinstance(ld.choice_label(entry), str)


def test_dropdown_choices_from_list_loras(root):
    entries = lora_info.list_loras(str(root), BLOCKS, {"style_ink": "InkAlias", "saber_v2": "saberOut"})
    assert ld.dropdown_choices(entries) == [
        ("a/twin.safetensors (same name twice)", "a/twin.safetensors"),
        ("b/twin.safetensors (same name twice)", "b/twin.safetensors"),
        ("chars/saber_v2.safetensors (used)", "chars/saber_v2.safetensors"),
        ("style_ink.safetensors (used via alias)", "style_ink.safetensors"),
    ]


def test_dropdown_choices_skips_broken():
    assert ld.dropdown_choices(None) == [] and ld.dropdown_choices("x") == []
    assert ld.dropdown_choices([None, {"path": ""}, {"path": 3}, {"path": "ok.safetensors"}]) == [
        ("ok.safetensors", "ok.safetensors")]


def test_current_choices_uses_the_injected_source(root):
    ld.set_source(lambda: str(root), lambda: {"style_ink": "InkAlias"})
    labels = [label for label, _ in ld.current_choices(BLOCKS)]
    assert "style_ink.safetensors (used via alias)" in labels and len(labels) == 4


def test_current_choices_missing_folder(tmp_path):
    ld.set_source(str(tmp_path / "nope"))
    assert ld.current_choices({}) == []


# ---------------------------------------------------------------- only listed files are read

def test_find_entry_exact_only(root):
    entries = lora_info.list_loras(str(root))
    assert ld.find_entry(entries, "style_ink.safetensors")["stem"] == "style_ink"
    for rel in ("STYLE_INK.safetensors", "style_ink", "", None, 5, "./style_ink.safetensors"):
        assert ld.find_entry(entries, rel) is None
    assert ld.find_entry(None, "style_ink.safetensors") is None


@pytest.mark.parametrize("rel", ["../outside.safetensors", "..", "", "a/../../outside.safetensors"])
def test_entry_file_refuses_paths_outside_root(root, rel):
    assert ld.entry_file(str(root), {"path": rel}) is None


def test_entry_file_inside(root):
    assert ld.entry_file(str(root), {"path": "chars/saber_v2.safetensors"}) == os.path.normpath(
        os.path.join(os.path.abspath(str(root)), "chars", "saber_v2.safetensors"))
    assert ld.entry_file(str(root), None) is None and ld.entry_file(None, {"path": "x"}) is None


def test_read_draft_refuses_unlisted_files(root, tmp_path):
    outside = write_lora(tmp_path / "outside.safetensors")
    write_civitai(outside, {"model": {"name": "Evil", "tags": ["style"]}, "trainedWords": ["evil"]})
    for rel in ("../outside.safetensors", str(outside), "missing.safetensors", "chars/saber_v2.json"):
        r = ld.read_draft(rel, {}, root=str(root))
        assert not r["ok"] and "not in the LoRA folder" in r["error"] and r["draft"] is None


def test_read_draft_errors():
    assert ld.read_draft("x.safetensors", {})["error"] == ld.NO_FOLDER
    for rel in (None, "", 5):
        assert ld.read_draft(rel, {}, root="C:/does/not/matter")["error"] == "Choose a LoRA first."


# ---------------------------------------------------------------- draft

def test_read_draft_character(root):
    ld.set_source(str(root))
    r = ld.read_draft("chars/saber_v2.safetensors", BLOCKS)
    assert r["ok"] and r["kind"] == "character" and r["reason"] == "Civitai tags: character"
    d = r["draft"]
    assert d["name"] == "Saber_2"  # "Saber" exists (case-insensitive unique)
    assert d["category"] == "PCharacter" and d["lora"] == "<lora:saber_v2:1>"
    assert d["text"] == "saber \\(fate\\), blonde hair,\narmor, gauntlets"
    assert d["thumb_source"].endswith("saber_v2.preview.png")
    assert any("already used by block Saber" in n for n in d["notes"])


def test_read_draft_duplicate_stem_note(root):
    r = ld.read_draft("a/twin.safetensors", {}, root=str(root))
    assert r["ok"] and r["kind"] == "unknown"
    assert any("same name" in n for n in r["draft"]["notes"])
    assert r["draft"]["category"] == "" and r["draft"]["text"] == ""


def test_read_draft_broken_sources_still_draft(root):
    p = write_lora(root / "broken.safetensors")
    write_civitai(p, b"{not json")
    p.with_name("broken.json").write_bytes(b"\xff\xfe")
    p.with_name("broken.preview.png").write_bytes(b"not a png")
    r = ld.read_draft("broken.safetensors", {}, root=str(root))
    assert r["ok"] and r["draft"]["name"] == "Broken" and r["draft"]["lora"] == "<lora:broken:1>"
    notes = " ".join(r["draft"]["notes"])
    assert "Civitai info skipped" in notes and "Forge metadata (.json) skipped" in notes
    # the broken preview file is found as a candidate, but loading it gives no image (no exception)
    assert ld.load_preview_image(r["draft"]["thumb_source"]) is None


def test_read_draft_file_gone_after_listing(root, monkeypatch):
    entries = lora_info.list_loras(str(root))
    monkeypatch.setattr(ld, "list_entries", lambda *a, **k: entries)
    os.remove(root / "style_ink.safetensors")
    r = ld.read_draft("style_ink.safetensors", {}, root=str(root))
    assert not r["ok"] and "cannot be read" in r["error"]


def test_redraft_keeps_the_name_unique_after_an_auto_save(root):
    r = ld.read_draft("style_ink.safetensors", {}, root=str(root))
    assert r["draft"]["name"] == "StyleInk"
    again = ld.redraft(r, {"StyleInk": {"category": "PStyle", "text": "x"}})
    assert again["draft"]["name"] == "StyleInk_2" and r["draft"]["name"] == "StyleInk"  # a new dict
    assert ld.redraft({"ok": False, "error": "x"}, {})["draft"] is None


# ---------------------------------------------------------------- draft -> form

def test_draft_form_mapping():
    draft = {"name": "Saber_2", "category": "PCharacter", "text": "saber,\narmor", "lora": "<lora:s:0.8>",
             "subs": [{"name": "x", "text": "y"}], "thumb_source": "p.png", "notes": ["n"]}
    form = ld.draft_form(draft)
    blank = subrows.blank_form()
    assert form["name"] == "Saber_2" and form["category"] == "PCharacter"
    assert form["text"] == "saber,\narmor" and form["lora"] == "<lora:s:0.8>"
    # everything else as New: weight 1, active, no slot, no sub-blocks, no bans, no ADetailer text
    for key in ("block_slot", "weight", "active", "chance", "bans", *subrows.ADETAILER_FIELDS):
        assert form[key] == blank[key], key
    assert form["rows"] == blank["rows"]
    values = subrows.form_values(form, with_chance=True)
    assert len(values) == len(subrows.form_values(blank, with_chance=True))
    # the form counts as modified against the blank form (a new block), so a switch would save it
    assert guard.is_modified({}, None, values, False)


@pytest.mark.parametrize("draft", [None, {}, "x", [], {"name": 5, "category": None, "text": ["a"], "lora": {}}])
def test_draft_form_empty_or_broken_draft_is_the_blank_form(draft):
    assert ld.draft_form(draft) == subrows.blank_form()


def test_draft_form_unknown_category_stays_empty():
    assert ld.draft_form({"name": "A", "category": "", "text": "t"})["category"] is None


def test_drafted_form_saves_through_the_normal_rule(root):
    # A drafted character form is valid as is (name, category, text): the Save rule accepts it.
    from pb_core import formsave
    r = ld.read_draft("chars/saber_v2.safetensors", BLOCKS, root=str(root))
    values = subrows.form_values(ld.draft_form(r["draft"]), with_chance=True)
    plan = formsave.plan_form_save(dict(BLOCKS), values, None, confirm=True)
    assert not plan["error"], plan["error"]
    saved = plan["blocks"]["Saber_2"]
    assert saved["lora"] == "<lora:saber_v2:1>" and saved["category"] == "PCharacter"
    assert parser.is_valid_name(plan["name"])


# ---------------------------------------------------------------- texts and escaping

HTMLISH = "&lt;i&gt;x&lt;/i&gt; <b>bold</b> \"q\" 'a' & y.safetensors"


def test_banner_text():
    assert ld.banner_text("chars/saber_v2.safetensors") == (
        "⚙ Draft from LoRA chars/saber_v2.safetensors — auto-generated, not reviewed yet. Check it and press Save.")
    assert "LoRA ? —" in ld.banner_text(None)


def test_banner_html_escapes_the_file_name():
    out = ld.banner_html(HTMLISH, '7"><script>')
    assert "<b>" not in out and "<i>" not in out and "<script>" not in out
    assert "&amp;lt;i&amp;gt;" in out and "&lt;b&gt;bold&lt;/b&gt;" in out and "&quot;q&quot;" in out
    assert out.startswith('<div class="pb-draft-banner" role="note" data-pb-draft="7&quot;&gt;&lt;script&gt;">')
    assert html.unescape(out.split(">", 1)[1].rsplit("<", 1)[0]) == ld.banner_text(HTMLISH)


def test_preview_html_escapes_everything():
    result = {"ok": True, "rel": HTMLISH, "kind": "<b>k</b>", "reason": "<i>r</i>",
              "draft": {"name": "<n>", "category": "<c>", "text": "a <lora:x:1> </pre><script>", "lora": "<lora:y:1>",
                        "notes": ["<img src=x onerror=alert(1)>", 5]}}
    out = ld.preview_html(result)
    for raw in ("<b>k", "<i>r", "<n>", "<c>", "<lora:", "</pre><script>", "<img src=x"):
        assert raw not in out, raw
    assert "&lt;img src=x onerror=alert(1)&gt;" in out and out.count("<li>") == 1
    assert "&amp;lt;i&amp;gt;x" in out and "&lt;b&gt;bold&lt;/b&gt;" in out


def test_preview_html_shows_the_draft(root):
    r = ld.read_draft("chars/saber_v2.safetensors", BLOCKS, root=str(root))
    out = ld.preview_html(r)
    assert "character</b> — Civitai tags: character" in out
    assert "<code>Saber_2</code>" in out and "<code>PCharacter</code>" in out
    assert '<pre class="pb-lp-text">saber \\(fate\\), blonde hair,\narmor, gauntlets</pre>' in out
    assert "⚠ LoRA already used by block Saber." in out and "<img" not in out


def test_preview_html_empty_and_unknown():
    out = ld.preview_html({"ok": True, "rel": "x.safetensors", "kind": "unknown", "reason": "",
                           "draft": {"name": "X", "category": "", "text": "", "lora": "", "notes": []}})
    assert "choose one yourself" in out and "<i>empty</i>" in out and "<i>none</i>" in out
    assert "pb-lp-notes" not in out
    assert ld.preview_html({"ok": True, "draft": None})  # broken draft: no exception


@pytest.mark.parametrize("result", [None, {}, {"ok": False}, {"ok": False, "error": "<b>bad</b>"}])
def test_preview_html_errors(result):
    out = ld.preview_html(result)
    assert out.startswith('<div class="pb-lora-preview-msg pb-lp-error">⚠ ') and "<b>" not in out


def test_preview_html_image_only_data_uris():
    r = {"ok": True, "rel": "x", "draft": {}}
    assert '<img class="pb-lp-image" alt="LoRA preview" src="data:image/webp;base64,QUJD">' in ld.preview_html(
        r, "data:image/webp;base64,QUJD")
    for bad in ("javascript:alert(1)", "http://x/y.png", 'data:image/png;base64,A" onerror="x', None, 5):
        out = ld.preview_html(r, bad)
        assert "onerror=\"" not in out
        if not (isinstance(bad, str) and bad.startswith("data:image/")):
            assert "<img" not in out


def test_preview_placeholder():
    assert ld.NO_FOLDER in ld.preview_placeholder(None, 0)
    assert "No LoRA files" in ld.preview_placeholder("C:/x/<b>", 0) and "<b>" not in ld.preview_placeholder("C:/x/<b>", 0)
    assert "Choose a LoRA" in ld.preview_placeholder("C:/x", 3)


# ---------------------------------------------------------------- preview image

def test_load_preview_image_scales_down(tmp_path):
    p = write_preview(tmp_path / "a.safetensors", size=(1000, 1500))
    img = ld.load_preview_image(str(p))
    assert img.size == (341, 512) and img.mode == "RGB"
    small = ld.load_preview_image(str(p), 100)
    assert max(small.size) == 100


def test_load_preview_image_modes(tmp_path):
    rgba = ld.load_preview_image(str(write_preview(tmp_path / "a.safetensors", mode="RGBA", color=(1, 2, 3, 4))))
    assert rgba.mode == "RGBA"
    pal = Image.new("P", (10, 10))
    pal.save(tmp_path / "p.png")
    assert ld.load_preview_image(str(tmp_path / "p.png")).mode in ("RGB", "RGBA")
    gray = Image.new("L", (10, 10))
    gray.save(tmp_path / "g.png")
    assert ld.load_preview_image(str(tmp_path / "g.png")).mode == "RGB"


def test_load_preview_image_broken(tmp_path, monkeypatch):
    (tmp_path / "bad.png").write_bytes(b"\x89PNG\r\n\x1a\nbroken")
    assert ld.load_preview_image(str(tmp_path / "bad.png")) is None
    assert ld.load_preview_image(str(tmp_path / "missing.png")) is None
    for bad in (None, "", 5):
        assert ld.load_preview_image(bad) is None
    p = write_preview(tmp_path / "big.safetensors", size=(40, 40))
    monkeypatch.setattr(ld, "MAX_IMAGE_PIXELS", 1000)
    assert ld.load_preview_image(str(p)) is None  # too many pixels: skipped, not decoded


def test_image_data_uri(tmp_path):
    img = Image.new("RGB", (600, 300), (10, 20, 30))
    uri = ld.image_data_uri(img)
    assert uri.startswith("data:image/webp;base64,")
    with Image.open(__import__("io").BytesIO(base64.b64decode(uri.split(",", 1)[1]))) as small:
        assert small.size == (ld.PREVIEW_IMAGE_PX, ld.PREVIEW_IMAGE_PX // 2)
    assert img.size == (600, 300)  # the original is not changed
    assert ld.image_data_uri(None) is None and ld.image_data_uri("x") is None


# ---------------------------------------------------------------- JS / CSS agree with the banner markup

def test_banner_class_names_match_js_and_css():
    js = (EXT_ROOT / "javascript" / "promptblocks_30_tab.js").read_text(encoding="utf-8")
    css = (EXT_ROOT / "style.css").read_text(encoding="utf-8")
    out = ld.banner_html("x", 1)
    assert 'class="pb-draft-banner"' in out
    assert '".pb-draft-banner"' in js and '"pb-draft-done"' in js and '"#pb_draft_banner"' in js
    assert "#pb_draft_banner .pb-draft-banner.pb-draft-done" in css


# ---------------------------------------------------------------- switching away from an unsaved draft (user decision)

@pytest.mark.parametrize("stale", [False, True])
@pytest.mark.parametrize("modified", [False, True])
@pytest.mark.parametrize("error", [None, "", "Text cannot be empty."])
def test_switch_refused_while_a_draft_is_in_the_form(stale, modified, error):
    # Any switch (tile, dropdown, New, a second Put) is refused while the draft state is set: never saved,
    # never dropped, whatever the form looks like.
    assert guard.switch_action(stale, modified, error, draft="HeroX") == "draft"
    assert guard.switch_action(stale, modified, error, draft="x") == "draft"


@pytest.mark.parametrize("draft", [None, "", False])
def test_no_draft_keeps_the_section_26_rule(draft):
    assert guard.switch_action(False, False, None, draft=draft) == "load"
    assert guard.switch_action(False, True, None, draft=draft) == "save"
    assert guard.switch_action(False, True, "bad", draft=draft) == "refuse"
    assert guard.switch_action(True, True, None, draft=draft) == "load"
    assert guard.switch_action(False, True, None) == "save"  # default: no draft


def test_draft_refusal_message():
    assert guard.draft_refusal_message("HeroX", "HeroX") == (
        "⚠ Unsaved LoRA draft `HeroX`: press Save to keep it, or Reload to discard it.")
    # the form's current Name wins (the user may have renamed the draft), else the drafted one
    assert "`MyHero`" in guard.draft_refusal_message("  MyHero ", "HeroX")
    assert "`HeroX`" in guard.draft_refusal_message("  ", "HeroX")
    assert "`HeroX`" in guard.draft_refusal_message(None, "HeroX")
    assert guard.draft_refusal_message("", None) == (
        "⚠ Unsaved LoRA draft: press Save to keep it, or Reload to discard it.")
    # a backtick cannot break the quote
    assert guard.draft_refusal_message("a`b", None).count("`") == 2
