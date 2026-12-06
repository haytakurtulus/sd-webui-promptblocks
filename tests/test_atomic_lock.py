"""Section 49 C: unique temp files (storage.atomic_write_bytes) and the blocks.json lock."""
import os
import threading

import pytest

from pb_core import create, lora_inbox, storage


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    monkeypatch.setattr(storage, "DATA_FILE", str(folder / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(folder / "thumbs"))
    return folder


def _tmp_files(folder):
    return [p.name for p in folder.rglob("*.tmp")]


def test_atomic_write_bytes_writes_and_leaves_no_tmp(tmp_path):
    path = tmp_path / "x.json"
    storage.atomic_write_bytes(str(path), b"one")
    storage.atomic_write_bytes(str(path), b"two")
    assert path.read_bytes() == b"two"
    assert _tmp_files(tmp_path) == []


def test_atomic_write_bytes_uses_unique_temp_names(tmp_path, monkeypatch):
    seen = []
    real = os.replace

    def spy(src, dst):
        seen.append(os.path.basename(src))
        return real(src, dst)

    monkeypatch.setattr(storage.os, "replace", spy)
    path = str(tmp_path / "x.json")
    storage.atomic_write_bytes(path, b"a")
    storage.atomic_write_bytes(path, b"b")
    assert len(set(seen)) == 2
    assert all(n.startswith("x.json.") and n.endswith(".tmp") for n in seen)


def test_failing_replace_removes_tmp_and_keeps_old_file(data, monkeypatch):
    storage.save_blocks({"a": {"category": "C", "text": "a"}})

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(storage.os, "replace", boom)
    with pytest.raises(OSError):
        storage.save_blocks({"b": {"category": "C", "text": "b"}})
    assert storage.load_blocks() == {"a": {"category": "C", "text": "a"}}
    assert _tmp_files(data) == []


def test_failing_replace_direct(tmp_path, monkeypatch):
    path = tmp_path / "x.json"
    path.write_bytes(b"old")

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(storage.os, "replace", boom)
    with pytest.raises(OSError):
        storage.atomic_write_bytes(str(path), b"new")
    assert path.read_bytes() == b"old"
    assert _tmp_files(tmp_path) == []


def test_save_blocks_and_backup_leave_no_tmp(data):
    storage.save_blocks({"a": {"category": "C", "text": "a"}})
    storage.save_blocks({"a": {"category": "C", "text": "b"}})  # makes a backup
    assert os.listdir(data / "backups")
    assert _tmp_files(data) == []


def test_save_thumb_leaves_no_tmp(data):
    Image = pytest.importorskip("PIL.Image")
    storage.save_thumb("saber", Image.new("RGB", (300, 200), (10, 20, 30)))
    assert (data / "thumbs" / "saber.webp").exists()
    with Image.open(data / "thumbs" / "saber.webp") as im:
        assert im.format == "WEBP" and max(im.size) == storage.THUMB_SIZE
    assert _tmp_files(data) == []


def test_lora_inbox_save_leaves_no_tmp(tmp_path):
    path = tmp_path / "lora_drafts.json"
    store = lora_inbox.normalize({"version": 1, "baseline_done": True, "entries": {}})
    assert lora_inbox.save(store, str(path)) is None
    assert path.exists()
    assert _tmp_files(tmp_path) == []


def test_lock_is_reentrant(data):
    with storage.lock():
        with storage.lock():
            storage.save_blocks({"a": {"category": "C", "text": "a"}})
        storage.backup_current()
    assert storage.load_blocks() == {"a": {"category": "C", "text": "a"}}


def test_create_response_under_lock(data):
    # create_response holds storage.lock() and save_blocks takes it again (RLock: no deadlock).
    result = create.create_response("saber", "Chars", "1girl")
    assert result["ok"] is True
    assert "saber" in storage.load_blocks()


def test_threads_read_modify_write_lose_nothing(data):
    storage.save_blocks({})
    n = 8
    start = threading.Barrier(n)
    errors = []

    def worker(i):
        try:
            start.wait()
            with storage.lock():
                blocks = dict(storage.load_blocks())
                blocks[f"b{i}"] = {"category": "C", "text": str(i)}
                storage.save_blocks(blocks)
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert not errors
    assert sorted(storage.load_blocks()) == sorted(f"b{i}" for i in range(n))
    assert _tmp_files(data) == []
