"""Design notes section 49 step A: an unreadable blocks.json (storage.BlocksFileError).

load_blocks raises a clear error, Generate leaves the prompts alone, the routes answer with an error body,
Restore works on a broken file (broken copy kept, no backup of it), and no save path overwrites the file.
"""
import datetime
import json
import os

import pytest

from pb_core import api, create, formsave, generate, guard, state, storage, subrows

GOOD = {"saber": {"category": "PChar", "text": "1girl, saber"}, "rin": {"category": "PChar", "text": "1girl, rin"}}
BROKEN = b'{"version": 1, "blocks": {\n  "saber": {"category": "PChar",\n'


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setattr(storage, "DATA_FILE", str(folder / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(folder / "thumbs"))
    monkeypatch.setattr(storage, "_now", lambda: datetime.datetime(2026, 12, 6, 16, 0, 0))
    return folder


def write_good(folder, blocks=GOOD):
    (folder / "blocks.json").write_text(json.dumps({"version": 1, "blocks": blocks}), encoding="utf-8")


def write_broken(folder, raw=BROKEN):
    (folder / "blocks.json").write_bytes(raw)


def listing(folder):
    # Every file below the data folder (relative names), to prove that nothing was written.
    return sorted(os.path.relpath(os.path.join(d, f), folder) for d, _, fs in os.walk(folder) for f in fs)


# ---------------------------------------------------------------- 1. load_blocks

def test_syntax_error_raises_with_line_column_and_hint(data):
    write_broken(data)
    with pytest.raises(storage.BlocksFileError) as exc:
        storage.load_blocks()
    msg = str(exc.value)
    assert "blocks.json" in msg and "line 3, column 1" in msg
    assert "More actions -> Backups" in msg
    msg.encode("ascii")  # console safe


@pytest.mark.parametrize("raw, word", [
    (b"", "line 1, column 1"),
    (b"\xff\xfe{}", "not UTF-8"),
    (b'{"version": 1, "blocks": {"a": {"text": "\xc3\xa9"}},}', "line 1"),  # trailing comma, UTF-8 text
    ('{"blocks": {"x": {"text": "ü ⚠"}} oops'.encode("utf-8"), "invalid JSON"),
])
def test_unreadable_variants_raise(data, raw, word):
    write_broken(data, raw)
    with pytest.raises(storage.BlocksFileError) as exc:
        storage.load_blocks()
    assert word in str(exc.value)
    str(exc.value).encode("ascii")


def test_os_error_raises(data, monkeypatch):
    # A folder where the file should be: open() fails with an OSError other than "not found".
    (data / "blocks.json").mkdir()
    with pytest.raises(storage.BlocksFileError) as exc:
        storage.load_blocks()
    assert "cannot be read" in str(exc.value) and "Backups" in str(exc.value)


def test_missing_file_is_empty(data):
    assert storage.load_blocks() == {}


@pytest.mark.parametrize("payload", ["[]", '{"blocks": [1]}', '"text"'])
def test_not_an_object_keeps_old_behaviour(data, capsys, payload):
    (data / "blocks.json").write_text(payload, encoding="utf-8")
    assert storage.load_blocks() == {}
    assert capsys.readouterr().out.count("blocks.json ignored") == 1


def test_valid_file_loads(data):
    write_good(data)
    assert storage.load_blocks() == GOOD


def test_error_is_an_exception_subclass():
    assert issubclass(storage.BlocksFileError, Exception)


# ---------------------------------------------------------------- 2. Generate

class FakeP:
    def __init__(self, prompt, negative="", n=2, hr=True):
        self.prompt = prompt
        self.negative_prompt = negative
        self.extra_generation_params = {}
        self.all_prompts = [prompt] * n
        self.all_negative_prompts = [negative] * n
        if hr:
            self.all_hr_prompts = [prompt] * n
            self.all_hr_negative_prompts = [negative] * n


@pytest.fixture
def isolated_state(monkeypatch):
    monkeypatch.setattr(state, "last_picks", {"txt2img": [], "img2img": []})
    monkeypatch.setattr(state, "last_generated", {"txt2img": True, "img2img": False})


def test_generate_leaves_prompts_unchanged(data, isolated_state):
    write_broken(data)
    p = FakeP("~saber, %PChar", negative="~rin")
    lines = []
    generate.process(p, "txt2img", (5, True, True), storage.load_blocks, hook_ready=lambda: False,
                     log=lines.append)
    assert p.all_prompts == ["~saber, %PChar"] * 2 and p.all_negative_prompts == ["~rin"] * 2
    assert p.all_hr_prompts == ["~saber, %PChar"] * 2 and p.all_hr_negative_prompts == ["~rin"] * 2
    errors = [ln for ln in lines if "ERROR" in ln]
    assert len(errors) == 1 and "blocks.json" in errors[0] and "line 3" in errors[0]
    errors[0].encode("ascii")
    assert generate.already_processed(p)  # marked: an ADetailer re-run on copy(p) changes nothing
    for key in (generate.TEMPLATE_INFOTEXT_KEY, generate.SEED_INFOTEXT_KEY, generate.PICKS_INFOTEXT_KEY):
        assert key not in p.extra_generation_params
    assert state.last_generated["txt2img"] is False and state.last_picks["txt2img"] == []


def test_generate_works_again_after_the_file_is_fixed(data, isolated_state):
    write_broken(data)
    generate.process(FakeP("~saber"), "txt2img", (5,), storage.load_blocks, hook_ready=lambda: False,
                     log=lambda *a: None)
    write_good(data)
    p = FakeP("~saber")
    generate.process(p, "txt2img", (5,), storage.load_blocks, hook_ready=lambda: False, log=lambda *a: None)
    assert p.all_prompts == ["1girl, saber"] * 2


# ---------------------------------------------------------------- 3. routes (pure bodies)

def test_blocks_body_broken_has_error_and_normal_shape(data):
    write_broken(data)
    body = api.blocks_body()
    assert "line 3" in body["error"] and body["blocks"] == {}
    assert body["block_symbol"] and body["category_symbol"] and body["name_pattern"]


def test_blocks_body_valid_has_no_error(data):
    write_good(data)
    body = api.blocks_body()
    assert "error" not in body and set(body["blocks"]) == set(GOOD)
    assert body == api.blocks_response(GOOD)


def test_create_response_broken_writes_nothing(data):
    write_broken(data)
    before = listing(data)
    res = create.create_response("newone", "PChar", "text")
    assert res["ok"] is False and "blocks.json" in res["error"]
    assert (data / "blocks.json").read_bytes() == BROKEN and listing(data) == before


def test_create_response_valid(data):
    write_good(data)
    assert create.create_response(" newone ", "PChar", "x") == {"ok": True, "name": "newone", "token": "~newone"}
    assert storage.load_blocks()["newone"] == {"category": "PChar", "text": "x"}
    assert create.create_response("saber", "PChar", "x")["ok"] is False


# ---------------------------------------------------------------- 5. Restore on a broken file

def test_restore_key_broken_file(data):
    write_broken(data)
    key, count = guard.restore_key("blocks-20261206-150000.json")
    assert count is None and "broken" in key
    assert guard.restore_key("blocks-20261206-150000.json")[0] == key  # stable while the file is unchanged
    write_broken(data, BROKEN + b"  ")
    assert guard.restore_key("blocks-20261206-150000.json")[0] != key  # any rewrite asks again


def test_restore_key_valid_file(data):
    write_good(data)
    key, count = guard.restore_key("f.json")
    assert count == 2 and key == repr(("f.json", guard.data_key(GOOD)))


def _make_backup(data, blocks=GOOD):
    folder = data / "backups"
    folder.mkdir(exist_ok=True)
    name = "blocks-20261206-150000.json"
    (folder / name).write_text(json.dumps({"version": 1, "blocks": blocks}), encoding="utf-8")
    return name


def test_restore_backup_over_broken_file_keeps_broken_copy_not_backup(data):
    name = _make_backup(data)
    write_broken(data)
    blocks = storage.restore_backup(name)
    assert blocks == GOOD and storage.load_blocks() == GOOD
    kept = data / "blocks.broken-20261206-160000.json"
    assert kept.read_bytes() == BROKEN
    # No backup of the broken file: the backups folder still holds only the restored one.
    assert os.listdir(data / "backups") == [name]


def test_restore_backup_over_valid_file_still_backs_up(data):
    name = _make_backup(data, {"old": {"category": "C", "text": "o"}})
    write_good(data)
    storage.restore_backup(name)
    assert len(os.listdir(data / "backups")) == 2
    assert not [f for f in os.listdir(data) if f.startswith("blocks.broken-")]


# ---------------------------------------------------------------- 8. no save path overwrites a broken file

def test_save_blocks_refuses_broken_file(data):
    write_broken(data)
    before = listing(data)
    with pytest.raises(storage.BlocksFileError):
        storage.save_blocks(GOOD)
    assert (data / "blocks.json").read_bytes() == BROKEN and listing(data) == before


def test_tab_save_path_stays_byte_identical(data):
    # The tab's Save / auto-save (form.on_save / form.switch) and every other writing handler do
    # load_blocks -> plan -> save_blocks: the load already fails, and save_blocks refuses on its own too.
    write_broken(data)
    before = listing(data)
    form = subrows.block_form({"neu": {"category": "PChar", "text": "t"}}, "neu")
    vals = subrows.form_values(form, with_chance=True)

    def save_path():
        blocks = storage.load_blocks()
        plan = formsave.plan_form_save(blocks, vals, None, confirm=True)
        storage.save_blocks(plan["blocks"])

    with pytest.raises(storage.BlocksFileError):
        save_path()
    # Even a plan built from {} (as if a caller had swallowed the error) is not written.
    plan = formsave.plan_form_save({}, vals, None, confirm=True)
    assert plan["error"] is None
    with pytest.raises(storage.BlocksFileError):
        storage.save_blocks(plan["blocks"])
    assert (data / "blocks.json").read_bytes() == BROKEN and listing(data) == before


def test_save_after_fix_works(data):
    write_broken(data)
    with pytest.raises(storage.BlocksFileError):
        storage.save_blocks(GOOD)
    write_good(data, {"a": {"category": "C", "text": "t"}})
    storage.save_blocks(GOOD)
    assert storage.load_blocks() == GOOD


def test_lora_inbox_count_tolerates_broken_file(data):
    from pb_core import lora_inbox
    write_broken(data)
    assert lora_inbox.count_now(None)["count"] == 0

