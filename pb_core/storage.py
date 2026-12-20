import contextlib
import datetime
import io
import json
import os
import re
import tempfile
import threading

from .text import plural

EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(EXT_ROOT, "data", "blocks.json")
THUMB_DIR = os.path.join(EXT_ROOT, "data", "thumbs")
# Tracked example blocks copied to DATA_FILE on the very first start (design notes section 41).
STARTER_FILE = os.path.join(EXT_ROOT, "examples", "starter_blocks.json")
# Tracked example thumbnails <name>.webp copied next to the starter blocks (design notes section 41b).
STARTER_THUMB_DIR = os.path.join(EXT_ROOT, "examples", "thumbs")
THUMB_SIZE = 128
MAX_BACKUPS = 20

# Clock used for backup file names; tests replace it (monkeypatch storage._now).
_now = datetime.datetime.now

# One process-wide lock for blocks.json writes (design notes section 49 C). save_blocks, backup_current and
# restore_backup hold it internally; callers that load -> change -> save (POST /promptblocks/create) hold it
# around the whole step with `with storage.lock():`. Re-entrant, so the nested save inside such a block works.
_LOCK = threading.RLock()


@contextlib.contextmanager
def lock():
    """Hold the blocks.json lock (re-entrant) for a read-modify-write step."""
    with _LOCK:
        yield


_BACKUP_RE = re.compile(r"^blocks-(\d{8})-(\d{6})(?:-(\d+))?\.json$")


class BlocksFileError(Exception):
    """blocks.json exists but cannot be read as JSON (syntax error, not UTF-8, an OS read error). The
    message is English and ASCII-only (safe for the Windows console): the file, the line / column of a JSON
    error, and how to recover (design notes section 49 A). A missing file is no error (no blocks yet), and
    a top level / "blocks" value that is not an object keeps its old behaviour (load_blocks: {})."""


RECOVER_HINT = "Restore a backup under More actions -> Backups in the PromptBlocks tab, or fix the file by hand."


def _ascii(text):
    return text.encode("ascii", "backslashreplace").decode("ascii")


def _file_label(path):
    # "data/blocks.json" for a file inside the extension folder, else the bare file name (ASCII-safe).
    try:
        rel = os.path.relpath(path, EXT_ROOT)
    except ValueError:  # another drive on Windows
        rel = ".."
    if rel.startswith(".."):
        rel = os.path.basename(path)
    return _ascii(rel.replace(os.sep, "/"))


def _read_data():
    """Parsed JSON of DATA_FILE. Raises FileNotFoundError when it is missing and BlocksFileError when it
    cannot be read or parsed."""
    label = _file_label(DATA_FILE)
    try:
        with open(DATA_FILE, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise
    except OSError as e:
        reason = type(e).__name__ + (f" ({e.strerror})" if e.strerror else "")
        raise BlocksFileError(_ascii(f"{label} cannot be read: {reason}. {RECOVER_HINT}")) from e
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise BlocksFileError(_ascii(f"{label} cannot be read: it is not UTF-8 text (bad byte at position "
                                     f"{e.start}). {RECOVER_HINT}")) from e
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise BlocksFileError(_ascii(f"{label} cannot be read: invalid JSON at line {e.lineno}, column {e.colno} "
                                     f"({e.msg}). {RECOVER_HINT}")) from e
    except (ValueError, RecursionError) as e:  # e.g. nesting too deep
        raise BlocksFileError(_ascii(f"{label} cannot be read: {type(e).__name__}. {RECOVER_HINT}")) from e


def load_blocks():
    """The "blocks" dict of DATA_FILE ({} when the file is missing). Raises BlocksFileError when the file
    cannot be read as JSON (section 49 A): callers must not treat that as "no blocks" (a save would replace
    the user's file)."""
    try:
        data = _read_data()
    except FileNotFoundError:
        return {}
    # Hand-edited data: a top level or "blocks" value that is not an object counts as "no blocks"
    # (one console line) instead of crashing every caller. Broken single entries are skipped by the
    # callers themselves. A missing "blocks" key is the old empty shape and stays silent.
    blocks = data.get("blocks", {}) if isinstance(data, dict) else None
    if not isinstance(blocks, dict):
        what = "top level" if not isinstance(data, dict) else "'blocks' value"
        print(f"[PromptBlocks] blocks.json ignored: its {what} is not a JSON object.")
        return {}
    return blocks


def file_stamp():
    """(size, mtime_ns) of DATA_FILE, or None when it does not exist / cannot be stat'ed. Changes whenever
    the file is rewritten; used as the Restore confirm key of an unreadable file (section 49 A)."""
    try:
        st = os.stat(DATA_FILE)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _starter_label():
    # "examples/starter_blocks.json" for the real file, else the bare file name (ASCII-safe).
    return _file_label(STARTER_FILE)


def seed_starter_blocks():
    """First start (design notes section 41): when DATA_FILE does not exist, copy STARTER_FILE there
    byte for byte (atomic write, no backup) and print one console line. An existing DATA_FILE (even an
    empty or broken one) is never touched. A missing or invalid starter file prints one line and writes
    nothing. Returns True only when the file was written. Never raises. After writing, the starter
    thumbnails are copied too (section 41b, _seed_starter_thumbs)."""
    try:
        if os.path.exists(DATA_FILE):
            return False
        label = _starter_label()
        try:
            with open(STARTER_FILE, "rb") as f:
                raw = f.read()
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            print(f"[PromptBlocks] starter blocks not added: cannot read {label} ({type(e).__name__})")
            return False
        blocks = data.get("blocks") if isinstance(data, dict) else None
        if (not isinstance(blocks, dict) or not blocks
                or not all(isinstance(b, dict) and isinstance(b.get("text"), str) for b in blocks.values())):
            print(f"[PromptBlocks] starter blocks not added: {label} is not valid block data")
            return False
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
        atomic_write_bytes(DATA_FILE, raw)
        n = len(blocks)
        t = _seed_starter_thumbs(blocks)
        extra = f" ({plural(t, 'thumbnail')})" if t else ""
        print(f"[PromptBlocks] first start: added {plural(n, 'example block')} from {label}{extra}")
        return True
    except Exception as e:
        print(f"[PromptBlocks] starter blocks not added: {type(e).__name__}")
        return False


def _seed_starter_thumbs(blocks):
    """Section 41b: copy STARTER_THUMB_DIR/<name>.webp into THUMB_DIR for every starter block <name>
    with a valid name, never over an existing file. Only called right after the starter blocks were
    written. A failure prints one line and never undoes the blocks file. Returns the number copied."""
    copied = 0
    try:
        if not os.path.isdir(STARTER_THUMB_DIR):
            return 0
        from .parser import is_valid_name
        for file_name in sorted(os.listdir(STARTER_THUMB_DIR)):
            name, ext = os.path.splitext(file_name)
            if ext != ".webp" or name not in blocks or not is_valid_name(name):
                continue
            src = os.path.join(STARTER_THUMB_DIR, file_name)
            if not os.path.isfile(src) or os.path.exists(thumb_path(name)):
                continue
            with open(src, "rb") as f:
                raw = f.read()
            os.makedirs(THUMB_DIR, exist_ok=True)
            atomic_write_bytes(thumb_path(name), raw)
            copied += 1
    except Exception as e:
        print(f"[PromptBlocks] starter thumbnails not (all) copied: {type(e).__name__}")
    return copied


def atomic_write_bytes(path, data):
    """Write `data` (bytes) to `path` atomically: a unique temp file in the same folder
    (<basename>.<random>.tmp), flush + fsync, then os.replace. Two writers never share a temp file, and
    the temp file is removed when anything fails before the replace (section 49 C). Errors are raised."""
    folder = os.path.dirname(os.path.abspath(path))
    f = tempfile.NamedTemporaryFile(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp", delete=False)
    tmp = f.name
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass


def image_bytes(img, fmt, **params):
    # Encoded bytes of a PIL image (for atomic_write_bytes).
    buf = io.BytesIO()
    img.save(buf, format=fmt, **params)
    return buf.getvalue()


def keep_broken_copy(path, is_valid, prefix, what):
    """Before a JSON data file at `path` is overwritten: if it exists and is not valid (not UTF-8 JSON, or
    is_valid(parsed) is false), keep a copy that is never pruned next to it, <prefix>.broken-YYYYmmdd-HHMMSS.json,
    and print one console line ("<file> was not valid <what>; ..."). Returns the copy's path or None. Never raises."""
    try:
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            raw = f.read()
        try:
            ok = bool(is_valid(json.loads(raw.decode("utf-8"))))
        except Exception:
            ok = False
        if ok:
            return None
        copy = os.path.join(os.path.dirname(path), prefix + ".broken-" + _now().strftime("%Y%m%d-%H%M%S") + ".json")
        atomic_write_bytes(copy, raw)
        print("[PromptBlocks] %s was not valid %s; kept a copy as %s"
              % (os.path.basename(path), what, os.path.basename(copy)))
        return copy
    except Exception:
        return None


def _keep_broken_copy():
    # load_blocks() treats a blocks.json whose top level / "blocks" value is not an object as empty, so
    # the next save would replace the user's (hand-edited, broken) file. Keep a copy that is never
    # pruned, next to it: blocks.broken-YYYYmmdd-HHMMSS.json. Never raises.
    return keep_broken_copy(DATA_FILE, lambda d: isinstance(d, dict) and isinstance(d.get("blocks", {}), dict),
                            "blocks", "block data")


def save_blocks(blocks):
    # Section 49 A: never replace a blocks.json that cannot be read (raises BlocksFileError). Every save
    # path loads first and fails there already; this is the last line of defence. Restore (restore_backup)
    # does not go through here. Holds the write lock (section 49 C).
    with _LOCK:
        try:
            _read_data()
        except FileNotFoundError:
            pass
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
        _keep_broken_copy()
        try:
            backup_current()
        except Exception as e:  # a failing backup must never block the save
            msg = f"[PromptBlocks] backup of blocks.json failed, saving anyway: {type(e).__name__}: {e}"
            print(msg.encode("ascii", "backslashreplace").decode("ascii"))
        payload = {"version": 1, "blocks": blocks}
        atomic_write_bytes(DATA_FILE, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))


# ---- Backups (design notes section 12) ----

def backup_dir():
    # Derived from DATA_FILE at call time, so code that points DATA_FILE elsewhere (tests) moves it too.
    return os.path.join(os.path.dirname(DATA_FILE), "backups")


def _backup_key(file_name):
    # Sort key (date, time, same-second counter) or None for files that are not backups.
    m = _BACKUP_RE.match(file_name)
    if not m:
        return None
    return m.group(1), m.group(2), int(m.group(3) or 1)


def _backup_files():
    # Backup file names, newest first. Missing / unreadable folder -> [].
    try:
        names = os.listdir(backup_dir())
    except OSError:
        return []
    names = [n for n in names if _backup_key(n) is not None and os.path.isfile(os.path.join(backup_dir(), n))]
    return sorted(names, key=_backup_key, reverse=True)


def backup_current():
    """Copy the current blocks.json into backup_dir() as blocks-YYYYmmdd-HHMMSS[-N].json.

    Returns the new backup's path, or None when there is no current file or it is byte-identical to the
    newest backup. Keeps the newest MAX_BACKUPS backups. Errors are raised (save_blocks catches them)."""
    with _LOCK:
        if not os.path.exists(DATA_FILE):
            return None
        with open(DATA_FILE, "rb") as f:
            data = f.read()
        folder = backup_dir()
        existing = _backup_files()
        if existing:
            with open(os.path.join(folder, existing[0]), "rb") as f:
                if f.read() == data:
                    return None
        os.makedirs(folder, exist_ok=True)
        stamp = _now().strftime("%Y%m%d-%H%M%S")
        file_name, n = f"blocks-{stamp}.json", 1
        while os.path.exists(os.path.join(folder, file_name)):
            n += 1
            file_name = f"blocks-{stamp}-{n}.json"
        path = os.path.join(folder, file_name)
        atomic_write_bytes(path, data)
        for old in _backup_files()[MAX_BACKUPS:]:
            os.remove(os.path.join(folder, old))
        return path


def _read_backup_blocks(file_name):
    # Parsed "blocks" dict of a backup file; raises on unreadable / malformed files.
    with open(os.path.join(backup_dir(), file_name), "r", encoding="utf-8") as f:
        blocks = json.load(f).get("blocks", {})
    if not isinstance(blocks, dict):
        raise ValueError("'blocks' is not an object")
    return blocks


def list_backups():
    """Backups, newest first: [{"file": name, "time": "YYYY-mm-dd HH:MM:SS", "count": int or None}].
    count is None for files that cannot be read or parsed. Never raises."""
    result = []
    for file_name in _backup_files():
        date, time, _ = _backup_key(file_name)
        try:
            count = len(_read_backup_blocks(file_name))
        except Exception:
            count = None
        result.append({"file": file_name,
                       "time": f"{date[:4]}-{date[4:6]}-{date[6:]} {time[:2]}:{time[2:4]}:{time[4:]}",
                       "count": count})
    return result


def backup_label(entry):
    # "2026-11-15 14:28:30 - 37 blocks" (dropdown label of one list_backups() entry).
    count = entry["count"]
    if count is None:
        return f"{entry['time']} - unreadable"
    return f"{entry['time']} - {plural(count, 'block')}"


def backup_choices():
    # (label, file name) pairs for a dropdown, newest first.
    return [(backup_label(e), e["file"]) for e in list_backups()]


def restore_backup(file_name):
    """Replace blocks.json with the backup `file_name` (a name from list_backups(), not a path).

    The current file is kept first: an invalid one (not JSON, or not block data) as a never-pruned
    blocks.broken-*.json copy (section 49 A; then no backup is made of it), a valid one as a normal backup (a
    failure here aborts the restore). Then the backup's bytes replace blocks.json atomically. Works on an
    unreadable blocks.json (it is never parsed here). Returns the restored blocks dict. Raises ValueError for unknown names
    and unreadable backups."""
    with _LOCK:
        if file_name not in _backup_files():
            raise ValueError(f"Unknown backup: {file_name!r}")
        try:
            blocks = _read_backup_blocks(file_name)
            with open(os.path.join(backup_dir(), file_name), "rb") as f:
                data = f.read()
        except Exception as e:
            raise ValueError(f"Backup {file_name} cannot be read: {e}") from e
        if _keep_broken_copy() is None:
            try:
                backup_current()
            except Exception as e:
                raise ValueError(f"Could not back up the current blocks.json, nothing restored: {e}") from e
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
        atomic_write_bytes(DATA_FILE, data)
        return blocks


def thumb_path(name):
    return os.path.join(THUMB_DIR, name + ".webp")


def tile_cache_dir():
    # Generated placeholder tiles of the block browser (pb_core.browser). Derived from THUMB_DIR at
    # call time, so code that points THUMB_DIR elsewhere (tests) moves this folder too.
    return os.path.join(os.path.dirname(THUMB_DIR), "tile_cache")


def thumb_mtime(name):
    path = thumb_path(name)
    return int(os.path.getmtime(path)) if os.path.exists(path) else None


def thumb_mtimes():
    """{block name: int mtime} of every <name>.webp in THUMB_DIR from ONE directory listing (os.scandir: on
    Windows the listing already carries the mtime, so no stat call per file). Same values as thumb_mtime(name)
    for names written by save_thumb; a missing / unreadable folder -> {}. Used by GET /promptblocks/blocks."""
    found = {}
    try:
        with os.scandir(THUMB_DIR) as entries:
            for entry in entries:
                if entry.name.endswith(".webp") and entry.is_file():
                    found[entry.name[:-len(".webp")]] = int(entry.stat().st_mtime)
    except OSError:
        return {}
    return found


def save_thumb(name, image):
    os.makedirs(THUMB_DIR, exist_ok=True)
    img = image.convert("RGB")
    img.thumbnail((THUMB_SIZE, THUMB_SIZE))
    atomic_write_bytes(thumb_path(name), image_bytes(img, "WEBP", quality=85))


def load_thumb(name):
    from PIL import Image

    path = thumb_path(name)
    if not os.path.exists(path):
        return None
    with Image.open(path) as im:
        return im.copy()


def rename_thumb(old, new):
    src = thumb_path(old)
    if os.path.exists(src):
        os.replace(src, thumb_path(new))


def delete_thumb(name):
    path = thumb_path(name)
    if os.path.exists(path):
        os.remove(path)