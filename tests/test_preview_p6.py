"""Design notes 54 step 0 (P6): the preview honours "Add ADetailer text" and the ADetailer integration
setting in every path (no Couple payload, Couple payload without regions, regions), as Generate does:
off -> no ADetailer additions at all (no tabs, errors, ban lines or ADetailer-only warnings).
On / not sent -> byte-identical to the response without the flags.
Section 54 step 3b: the comparison with a verbatim copy of the pre-fix preview.py (legacy_preview_p6.py,
old engine) was retargeted to the current preview itself (flags on / missing vs not sent): the preview now
runs on engine v2, so the old module no longer describes the same expansion."""
import json

import pytest

from pb_core import preview, storage

BLOCKS = {
    # Mia's ADetailer texts produce every kind of ADetailer-only output: an unknown name (~Ghost), an
    # all-inactive category (%Empty), a ban line (her own ban silences ~happy) and an error (cycle).
    "Mia": {"category": "PChar", "text": "1girl, mia", "bans": ["~happy"],
            "adetailer": ["~Ghost, %Empty, ~happy, blue eyes", "~loop", "", ""]},
    "Alice": {"category": "PChar", "text": "1girl, alice", "lora": "<lora:alice:0.8>",
              "adetailer": ["green eyes", "", "alice hands", ""]},
    "Bella": {"category": "PChar", "text": "1girl, bella", "adetailer": ["red eyes", "", "", ""]},
    "Light": {"category": "PBg", "text": "forest", "adetailer": ["soft light", "", "", ""]},
    "happy": {"category": "PEmo", "text": "smile"},
    "off": {"category": "Empty", "text": "nothing", "active": False},
    "loop": {"category": "PLoop", "text": "~loop"},
}
SEED = 11
PROMPT = "masterpiece, ~Mia, ~happy"
REGION_PROMPT = "masterpiece, ~Light\n2girls, ~Mia\n2girls, ~Bella"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def load(blocks=BLOCKS):
    return lambda: json.loads(json.dumps(blocks))


def couple_payload(enable=True, direction="Horizontal", background="First Line"):
    return {"enable": enable, "compatibility": True, "mode": "Basic", "separator": "",
            "direction": direction, "background": background}


def ad_payload():
    return {"enable": True, "tab_enable": True, "model": "face_yolov8n.pt", "prompt": ""}


def run(fn, prompt, **kw):
    return fn(prompt, SEED, load=load(), **kw)


def dumps(body):
    return json.dumps(body, ensure_ascii=False)


def assert_no_adetailer(body):
    assert body["adetailer"] == {"tabs": [], "errors": []}
    assert "ad_parts" not in body
    assert not any("ADetailer" in line for line in body["bans"])
    assert "~Ghost" not in body["unknown"]
    assert "Empty" not in body["all_inactive"]


def test_fixture_really_has_adetailer_only_output():
    # Guard for the tests below: with ADetailer text on, every ADetailer-only part is present.
    body = run(preview.preview_response, PROMPT)
    assert body["adetailer"]["tabs"] and body["adetailer"]["errors"]
    assert any("ADetailer" in line for line in body["bans"])
    assert "~Ghost" in body["unknown"] and "Empty" in body["all_inactive"]


PATHS = {
    "no_payload": {},
    "couple_disabled": {"couple_payload": couple_payload(enable=False), "ad_payload": ad_payload(),
                        "couple_enabled": True},
    "couple_setting_off": {"couple_payload": couple_payload(), "couple_enabled": False},
    "no_separator_in_prompt": {"couple_payload": couple_payload(), "couple_enabled": True},
}


@pytest.mark.parametrize("path", sorted(PATHS))
@pytest.mark.parametrize("off", [{"add_adetailer": False}, {"adetailer_enabled": False},
                                 {"add_adetailer": False, "adetailer_enabled": False}])
def test_adetailer_text_off_without_regions(path, off):
    body = run(preview.preview_response, PROMPT, **PATHS[path], **off)
    assert_no_adetailer(body)
    assert "regions" not in body
    # The main expansion itself is unchanged.
    ref = run(preview.preview_response, PROMPT, **PATHS[path])
    assert ref["adetailer"]["tabs"]  # the reference really has ADetailer output
    assert body["text"] == ref["text"] and body["subs_picked"] == ref["subs_picked"]
    assert body["bans"] == [line for line in ref["bans"] if "ADetailer" not in line]


@pytest.mark.parametrize("off", [{"add_adetailer": False}, {"adetailer_enabled": False}])
def test_adetailer_text_off_with_regions(off):
    body = run(preview.preview_response, REGION_PROMPT, couple_payload=couple_payload(),
               ad_payload=ad_payload(), couple_enabled=True, **off)
    assert "regions" in body
    assert_no_adetailer(body)


def test_keep_loras_off_alone_keeps_adetailer_lines():
    body = run(preview.preview_response, PROMPT, keep_loras=False)
    assert body["adetailer"]["tabs"]


@pytest.mark.parametrize("prompt", [PROMPT, REGION_PROMPT, "~Alice, %PChar, ~Nope", "", "%PBg?50, ~Bella"])
@pytest.mark.parametrize("path", sorted(PATHS) + ["regions"])
@pytest.mark.parametrize("flags", [{}, {"add_adetailer": True}, {"add_adetailer": None},
                                   {"add_adetailer": True, "keep_loras": True},
                                   {"keep_loras": False}, {"add_adetailer": True, "keep_loras": False}])
def test_on_or_missing_is_identical_to_before(prompt, path, flags):
    kw = dict(PATHS.get(path, {"couple_payload": couple_payload(), "ad_payload": ad_payload(),
                               "couple_enabled": True}))
    ref = run(preview.preview_response, prompt, **kw)  # flags not sent
    kw.update(flags)
    assert dumps(run(preview.preview_response, prompt, **kw)) == dumps(ref)


def test_cycle_in_main_prompt_still_an_error():
    body = run(preview.preview_response, "~loop", add_adetailer=False)
    assert "error" in body
