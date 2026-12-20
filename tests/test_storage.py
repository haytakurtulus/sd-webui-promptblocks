import os
import pytest

from pb_core import storage


def test_save_then_load(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "data" / "blocks.json"))
    blocks = {"saber": {"category": "PCharacter", "text": "1girl, şeker"}}
    storage.save_blocks(blocks)
    assert storage.load_blocks() == blocks
    assert not list((tmp_path / "data").glob("*.tmp"))


def test_load_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "nope.json"))
    assert storage.load_blocks() == {}


def test_thumb_roundtrip(tmp_path, monkeypatch):
    Image = pytest.importorskip("PIL.Image")
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))

    storage.save_thumb("saber", Image.new("RGBA", (512, 768), (255, 0, 0, 255)))
    thumb = storage.load_thumb("saber")
    assert max(thumb.size) == storage.THUMB_SIZE
    assert thumb.size == (85, 128)
    assert storage.thumb_mtime("saber") is not None

    storage.delete_thumb("saber")
    assert storage.load_thumb("saber") is None
    assert storage.thumb_mtime("saber") is None

def test_thumb_mtimes_matches_thumb_mtime(tmp_path, monkeypatch):
    # GET /promptblocks/blocks lists the thumbnail folder once (os.scandir) instead of a check per block;
    # the values must equal thumb_mtime(name) for every name, and other files are ignored.
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    assert storage.thumb_mtimes() == {}  # folder missing
    os.makedirs(storage.THUMB_DIR)
    for name in ("saber", "Rin_2"):
        with open(os.path.join(storage.THUMB_DIR, name + ".webp"), "wb") as fh:
            fh.write(b"x")
    open(os.path.join(storage.THUMB_DIR, "notes.txt"), "w").close()
    os.makedirs(os.path.join(storage.THUMB_DIR, "dir.webp"))
    got = storage.thumb_mtimes()
    assert got == {"saber": storage.thumb_mtime("saber"), "Rin_2": storage.thumb_mtime("Rin_2")}
    assert storage.thumb_mtime("nope") is None and "nope" not in got
