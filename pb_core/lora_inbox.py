"""LoRA draft inbox (design notes section 47, "Step 3"): new LoRA files wait here as drafts until the user opens
and saves them, or dismisses them. Pure Python: no gradio, no WebUI imports.

Storage `data/lora_drafts.json` (next to blocks.json, never inside it):
    {"version": 1, "baseline_done": bool, "entries": {"<relative path>": {"state": "waiting"|"dismissed"|"ignored",
                                                                          "seen": "<ISO date-time>"}}}
"Done" is not stored: a LoRA that a block uses (file stem or alias) leaves the inbox by itself, and comes back
if no block uses it any more while its entry is still "waiting". A missing / broken file is an empty inbox; a
broken file is kept as lora_drafts.broken-<time>.json before it is overwritten (storage.keep_broken_copy).

What is here:
  inbox_file / load / save / normalize          the storage (atomic write, never raises)
  scan                                          record new unused LoRAs as "waiting" (after the first-scan choice)
  choose_baseline                               the first-scan question: add all as drafts / only new ones
  dismiss / restore                             waiting <-> dismissed
  view                                          the three groups shown (drafts, waiting for info, dismissed)
  count                                         the tab button's number, cheap (no folder walk, no file read)
  build_tiles                                   gallery tiles (drafted name, kind, preview or initials image)
  question_html / note_html / labels / messages every text shown (file names escaped)

Scans happen only when the caller asks (Forge start, tab open, Refresh, the accordion's ↻); nothing polls.
Nothing here writes inside the LoRA folder; only lora_drafts.json and the tile cache folder are written.
"""
import datetime
import hashlib
import html
import json
import os

from . import browser, lora_draft, lora_info, parser, storage
from .text import plural, plural_s

VERSION = 1
FILE_NAME = "lora_drafts.json"
BROKEN_PREFIX = "lora_drafts"
STATES = ("waiting", "dismissed", "ignored")
GROUPS = ("drafts", "noinfo", "dismissed")
MAX_TILES = browser.MAX_TILES      # tiles per group; "Dismiss all shown" acts on the shown ones only
TILE_SIZE = browser.TILE_SIZE
TILE_FOLDER = "lora_inbox"         # below storage.tile_cache_dir()
INFO_SUFFIX = lora_info.CIVITAI_INFO_SUFFIX
_CACHE_LIMIT = 4096

# Clock of the "seen" dates; tests replace it (monkeypatch lora_inbox._now).
_now = datetime.datetime.now


# ---------------------------------------------------------------- storage

def inbox_file():
    """data/lora_drafts.json, derived from storage.DATA_FILE at call time (tests and the devtools servers move
    DATA_FILE into a scratch folder, which moves this file too)."""
    return os.path.join(os.path.dirname(storage.DATA_FILE), FILE_NAME)


def empty():
    return {"version": VERSION, "baseline_done": False, "entries": {}}


def _valid_file(data):
    # What a file must look like to be overwritten without keeping a broken copy.
    return isinstance(data, dict) and isinstance(data.get("entries", {}), dict)


def normalize(data):
    """A clean store from any parsed JSON value: unknown / broken parts dropped, defaults for missing fields.
    Entries need a non-empty string key and a known state; a missing / non-string "seen" becomes ""."""
    store = empty()
    if not _valid_file(data):
        return store
    store["baseline_done"] = data.get("baseline_done") is True
    for rel, entry in list(data.get("entries", {}).items()):
        if not isinstance(rel, str) or not rel or not isinstance(entry, dict):
            continue
        state = entry.get("state")
        if state not in STATES:
            continue
        seen = entry.get("seen")
        store["entries"][rel] = {"state": state, "seen": seen if isinstance(seen, str) else ""}
    return store


def load(path=None):
    """The store from `path` (default inbox_file()). Missing, unreadable or broken file -> empty(). Never raises."""
    path = inbox_file() if path is None else path
    try:
        if not os.path.exists(path):
            return empty()
        with open(path, "rb") as f:
            return normalize(json.loads(f.read().decode("utf-8")))
    except Exception:
        return empty()


def save(store, path=None):
    """Write the store atomically (storage.atomic_write_bytes); a broken existing file is kept first as
    lora_drafts.broken-<time>.json. Returns None, or a short English error. Never raises."""
    path = inbox_file() if path is None else path
    try:
        data = normalize(store)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        storage.keep_broken_copy(path, _valid_file, BROKEN_PREFIX, "LoRA draft data")
        storage.atomic_write_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
        return None
    except Exception as e:
        return "Could not write %s (%s)." % (FILE_NAME, type(e).__name__)


def now_text():
    try:
        return _now().isoformat(timespec="seconds")
    except Exception:
        return ""


# ---------------------------------------------------------------- listing helpers

def _listing(listing):
    # {path: used?} of lora_info.list_loras entries (anything else skipped).
    result = {}
    for e in listing if isinstance(listing, list) else []:
        if isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"]:
            used = e.get("used_by")
            result[e["path"]] = bool(used) if isinstance(used, list) else False
    return result


def unclaimed(listing, store=None):
    """Listed LoRAs that no block uses (stem or alias), in the listing's order; with `store`, only those that have
    no entry in it yet (after "Ask the first-scan question again" the waiting / dismissed ones are kept, section 47
    step 3b, and are not asked about again)."""
    known = normalize(store)["entries"] if store is not None else {}
    return [rel for rel, used in _listing(listing).items() if not used and rel not in known]


def _roots(root):
    # Section 51: a folder or a list of folders -> [folder, ...] (strings only, order kept). No disk access.
    items = root if isinstance(root, (list, tuple)) else [root]
    return [r for r in items if isinstance(r, str) and r]


def lora_file(root, rel):
    """Absolute path of the LoRA `rel` below `root` (a folder, or a list of folders: section 51, the first folder
    that has the file, else the first folder), or None (outside every folder, bad input)."""
    roots = _roots(root)
    if not isinstance(rel, str) or not rel or not roots:
        return None
    paths = [p for p in (lora_draft.entry_file(r, {"path": rel}) for r in roots) if p]
    if len(paths) > 1:
        for path in paths:
            try:
                if os.path.isfile(path):
                    return path
            except (OSError, ValueError, TypeError):
                continue
    return paths[0] if paths else None


def has_info(root, rel):
    """Whether `<stem>.civitai.info` exists next to the LoRA file. Never raises."""
    path = lora_file(root, rel)
    if not path:
        return False
    try:
        return os.path.isfile(os.path.splitext(path)[0] + INFO_SUFFIX)
    except (OSError, ValueError, TypeError):
        return False


def _copy(store):
    store = normalize(store)
    store["entries"] = {k: dict(v) for k, v in store["entries"].items()}
    return store


# ---------------------------------------------------------------- scan and actions

def scan(store, listing, folder_ok=True, now=None):
    """One scan. Before the first-scan choice nothing is recorded (the question is shown), except that a scan
    of an existing folder (`folder_ok`) with no unclaimed LoRA marks the choice done (nothing to ask). After it,
    every listed path that is not in the store and that no block uses becomes "waiting" (seen = now).
    Known entries keep their state; deleted files keep their entry (harmless). Returns (store, changed)."""
    store = _copy(store)
    paths = _listing(listing)
    if not store["baseline_done"]:
        if folder_ok is True and not unclaimed(listing, store):
            store["baseline_done"] = True
            return store, True
        return store, False
    seen = now if isinstance(now, str) else now_text()
    changed = False
    for rel, used in paths.items():
        if not used and rel not in store["entries"]:
            store["entries"][rel] = {"state": "waiting", "seen": seen}
            changed = True
    return store, changed


def choose_baseline(store, listing, add_all, now=None):
    """The first-scan answer: every listed unclaimed LoRA becomes "waiting" (add_all True) or "ignored" (still
    in the Create from LoRA dropdown, never in the inbox). Asked once: after the choice this changes nothing.
    Returns (store, number of LoRAs marked, changed)."""
    store = _copy(store)
    if store["baseline_done"]:
        return store, 0, False
    seen = now if isinstance(now, str) else now_text()
    state = "waiting" if add_all is True else "ignored"
    n = 0
    for rel in unclaimed(listing, store):
        if rel not in store["entries"]:
            store["entries"][rel] = {"state": state, "seen": seen}
            n += 1
    store["baseline_done"] = True
    return store, n, True


def ask_again(store):
    """Section 47 step 3b, "Ask the first-scan question again": every "ignored" entry is removed and the first-scan
    choice is reset, so the next scan / view asks again (about every unclaimed LoRA without an entry). "waiting" and
    "dismissed" entries are kept. Nothing ignored -> no change. Returns (store, number removed, changed)."""
    store = _copy(store)
    ignored = [rel for rel, e in store["entries"].items() if e["state"] == "ignored"]
    if not ignored:
        return store, 0, False
    for rel in ignored:
        del store["entries"][rel]
    store["baseline_done"] = False
    return store, len(ignored), True


def dismiss(store, rels):
    """Every "waiting" entry of `rels` (a path or a list of paths) becomes "dismissed". Returns (store, n)."""
    store = _copy(store)
    rels = [rels] if isinstance(rels, str) else rels if isinstance(rels, (list, tuple)) else []
    n = 0
    for rel in rels:
        entry = store["entries"].get(rel) if isinstance(rel, str) else None
        if entry and entry["state"] == "waiting":
            entry["state"] = "dismissed"
            n += 1
    return store, n


def restore(store, rel):
    """A "dismissed" entry becomes "waiting" again (its seen date is kept). Returns (store, restored?)."""
    store = _copy(store)
    entry = store["entries"].get(rel) if isinstance(rel, str) else None
    if not entry or entry["state"] != "dismissed":
        return store, False
    entry["state"] = "waiting"
    return store, True


def _ordered(store, rels):
    # Newest first (seen, ISO text), then path (case-insensitive, then exact).
    rels = sorted(rels, key=lambda r: (r.lower(), r))
    return sorted(rels, key=lambda r: store["entries"][r]["seen"], reverse=True)


def view(store, listing, root):
    """What the inbox shows: {"baseline_needed", "unclaimed" (number of unclaimed LoRAs without an entry, for the
    question), "drafts" (waiting, with .civitai.info), "noinfo" (waiting, without it), "dismissed"}, each list newest
    first, then by path, and "ignored" (number of ignored entries: the "ask again" button, section 47 step 3b).
    Only listed (existing) files that no block uses appear. Never raises."""
    store = normalize(store)
    paths = _listing(listing)
    free = unclaimed(listing, store)
    result = {"baseline_needed": not store["baseline_done"] and bool(free), "unclaimed": len(free),
              "drafts": [], "noinfo": [], "dismissed": [],
              "ignored": sum(1 for e in store["entries"].values() if e["state"] == "ignored")}
    if not store["baseline_done"]:
        return result
    for rel, entry in store["entries"].items():
        if rel not in paths or paths[rel]:
            continue
        if entry["state"] == "waiting":
            result["drafts" if has_info(root, rel) else "noinfo"].append(rel)
        elif entry["state"] == "dismissed":
            result["dismissed"].append(rel)
    for group in GROUPS:
        result[group] = _ordered(store, result[group])
    return result


def first_waiting(view_result):
    """"Open next": the first draft (with info) of a view, or None."""
    drafts = view_result.get("drafts") if isinstance(view_result, dict) else None
    return drafts[0] if isinstance(drafts, list) and drafts else None


def count(store, blocks, root, aliases=None):
    """The tab button's notice: {"count": waiting drafts with .civitai.info whose file exists and that no block
    uses, "baseline_needed": the first-scan question is still open}. Cheap: no folder walk, no LoRA file is
    opened (one stat per waiting entry). "waiting for info" LoRAs are not counted (user decision Q1 a).
    Never raises."""
    try:
        store = normalize(store)
        root_ok = any(os.path.isdir(r) for r in _roots(root))
        if not root_ok:
            return {"count": 0, "baseline_needed": False}
        if not store["baseline_done"]:
            return {"count": 0, "baseline_needed": True}
        used = lora_info.used_lora_names(blocks)
        aliases = aliases if isinstance(aliases, dict) else {}
        n = 0
        for rel, entry in store["entries"].items():
            if entry["state"] != "waiting":
                continue
            path = lora_file(root, rel)
            if not path or not os.path.isfile(path):
                continue
            stem = os.path.splitext(os.path.basename(path))[0]
            alias = aliases.get(stem)
            if stem in used or (isinstance(alias, str) and alias in used):
                continue
            if os.path.isfile(os.path.splitext(path)[0] + INFO_SUFFIX):
                n += 1
        return {"count": n, "baseline_needed": False}
    except Exception:
        return {"count": 0, "baseline_needed": False}


def count_now(root, aliases=None):
    """count() of the stored inbox against the saved blocks (body of GET /promptblocks/lora_inbox). A broken
    blocks.json counts as no blocks. Never raises."""
    try:
        blocks = storage.load_blocks()
    except Exception:
        blocks = {}
    return count(load(), blocks, root, aliases)


# ---------------------------------------------------------------- tiles

_INFO_CACHE = {}


def _stat(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except (OSError, ValueError, TypeError):
        return None


def _stat_key(path):
    # Every file read_lora looks at: the LoRA, its sidecars and the preview candidates.
    base = os.path.splitext(path)[0]
    sidecars = [INFO_SUFFIX, ".json"] + list(lora_info._PREVIEW_SUFFIXES)
    return (_stat(path),) + tuple(_stat(base + s) for s in sidecars)


def _tile_info(info, kind):
    # The few fields a tile needs, as plain strings (no tag lists, no sidecar texts): read_lora's full dict is
    # ~40 KB per LoRA (tag frequencies), so it is never kept.
    info = lora_info.clean_info(info)
    return {"kind": kind if kind in lora_info.KINDS else "unknown", "stem": info["stem"],
            "title": info["civitai"]["name"], "preview": info["preview"]["path"]}


def read_tile_info(path):
    """{"kind", "stem", "title" (Civitai model name or ""), "preview" (image path or None)} of the LoRA at `path`:
    what an inbox tile needs. Cached in memory (only these small values) until one of the LoRA's files changes;
    the preview panel and Put into form read the LoRA fresh (lora_draft.read_draft). Never raises."""
    try:
        key = _stat_key(path)
        hit = _INFO_CACHE.get(path)
        if hit and hit[0] == key:
            return dict(hit[1])
        info = lora_info.read_lora(path)
        kind, _ = lora_info.classify(info)
        small = _tile_info(info, kind)
        if len(_INFO_CACHE) >= _CACHE_LIMIT:
            _INFO_CACHE.clear()
        _INFO_CACHE[path] = (key, small)
        return dict(small)
    except Exception:
        return {"kind": "unknown", "stem": "", "title": "", "preview": None}


def tile_name(tile_info, blocks):
    """The drafted block name of a tile (lora_info.block_name: Civitai name or stem, unique against `blocks`)."""
    t = tile_info if isinstance(tile_info, dict) else {}
    return lora_info.block_name({"stem": t.get("stem"), "civitai": {"name": t.get("title")}}, blocks)


def _preview_tile(source, folder):
    # A TILE_SIZE webp of the preview image in `folder`, named by (path, mtime, size); written once.
    st = _stat(source)
    if st is None:
        return None
    digest = hashlib.sha1(("%s|%s|%s" % (source, st[0], st[1])).encode("utf-8", "surrogatepass")).hexdigest()[:20]
    path = os.path.join(folder, "lora_%s.webp" % digest)
    if os.path.exists(path):
        return path
    img = lora_draft.load_preview_image(source, TILE_SIZE)
    if img is None:
        return None
    os.makedirs(folder, exist_ok=True)
    img = img.convert("RGB")
    img.thumbnail((TILE_SIZE, TILE_SIZE))
    storage.atomic_write_bytes(path, storage.image_bytes(img, "WEBP", quality=85))
    return path


def tile_folder():
    return os.path.join(storage.tile_cache_dir(), TILE_FOLDER)


def build_tiles(groups, root, blocks, folder=None, limit=MAX_TILES):
    """Gallery tiles of each group ({group: [rel, ...]}): {group: [{"rel", "name" (drafted block name),
    "kind", "image" (file path: the LoRA preview as a small webp, else an initials tile)}]}, at most `limit`
    per group. A LoRA whose tile cannot be made is left out (the returned list is what is shown). Old preview
    tiles in `folder` that no group uses any more are removed. Never raises."""
    folder = tile_folder() if folder is None else folder
    result, keep = {}, set()
    for group, rels in (groups.items() if isinstance(groups, dict) else []):
        tiles = []
        for rel in (rels if isinstance(rels, list) else [])[:limit]:
            try:
                path = lora_file(root, rel)
                if not path:
                    continue
                t = read_tile_info(path)
                kind, name = t["kind"], tile_name(t, blocks)
                image = _preview_tile(t["preview"], folder) if t["preview"] else None
                if image:
                    keep.add(os.path.basename(image))
                else:
                    image = browser.placeholder_file(name if parser.is_valid_name(name) else "Lora", folder,
                                                     TILE_SIZE)
                tiles.append({"rel": rel, "name": name, "kind": kind, "image": image})
            except Exception:
                continue
        result[group] = tiles
    try:
        for entry in os.listdir(folder):
            if entry.startswith("lora_") and entry.endswith(".webp") and entry not in keep:
                try:
                    os.remove(os.path.join(folder, entry))
                except OSError:
                    pass
    except OSError:
        pass
    return result


# ---------------------------------------------------------------- everything the UI shows

def current(show_dismissed=False, scan_now=False):
    """The inbox as the tab shows it now, for the LoRA folders of lora_draft.set_source:
    {"root" (the first folder or None), "roots" (all of them, section 51), "baseline_needed", "unclaimed", "view"
    (see view()), "tiles" (build_tiles of drafts, noinfo and, only with show_dismissed, dismissed; the others []),
    "error" (None or a short English text)}.
    scan_now: scan first (lora_drafts.json is written only when the scan changed something). Without a folder
    nothing is read or written. Never raises."""
    data = {"root": None, "roots": [], "baseline_needed": False, "unclaimed": 0,
            "view": {**{g: [] for g in GROUPS}, "ignored": 0}, "tiles": {g: [] for g in GROUPS}, "error": None}
    try:
        roots = lora_draft.source_roots()
        data.update(root=roots[0] if roots else None, roots=roots)
        if not roots:
            return data
        blocks = storage.load_blocks()
        listing = lora_draft.list_entries(blocks, roots)
        store = load()
        if scan_now:
            store, changed = scan(store, listing, folder_ok=any(os.path.isdir(r) for r in roots))
            if changed:
                data["error"] = save(store)
        v = view(store, listing, roots)
        groups = {"drafts": v["drafts"], "noinfo": v["noinfo"]}
        if show_dismissed is True:
            groups["dismissed"] = v["dismissed"]
        tiles = build_tiles(groups, roots, blocks)
        for g in GROUPS:
            tiles.setdefault(g, [])
        data.update(baseline_needed=v["baseline_needed"], unclaimed=v["unclaimed"], view=v, tiles=tiles)
    except Exception as e:  # e.g. a blocks.json that is not JSON: an empty inbox, the reason in the status
        data["error"] = "LoRA drafts not available (%s)." % type(e).__name__
    return data


def listing_now():
    """(folders, lora_draft.list_entries listing) of the injected folders (section 51: a list) against the saved
    blocks; (None, []) without a folder. For the first-scan answer."""
    roots = lora_draft.source_roots()
    if not roots:
        return None, []
    return roots, lora_draft.list_entries(storage.load_blocks(), roots)


# ---------------------------------------------------------------- texts

QUESTION_TEMPLATE = ("{n} LoRA{s} {have} no block yet. Should {they} wait here as drafts? (Asked once; nothing is saved "
                     "until you open a draft and press Save.)")
ADD_ALL_LABEL = "Add them as drafts"
ONLY_NEW_LABEL = "Only LoRAs added from now on"


def question_html(n):
    n = n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else 0
    text = QUESTION_TEMPLATE.format(n=n, s=plural_s(n), have="has" if n == 1 else "have",
                                    they="it" if n == 1 else "they")
    return '<div class="pb-inbox-question">%s</div>' % html.escape(text)


def gallery_label(group, n):
    return {"drafts": "Drafts (%d)", "noinfo": "Waiting for info (%d)", "dismissed": "Dismissed (%d)"}[group] % n


def tile_tip(tile):
    """Tooltip of one tile: the relative path, then the guessed kind."""
    return "%s\nKind: %s" % (tile.get("rel", ""), tile.get("kind", "unknown"))


def note_html(view_result, tiles, count_value):
    """The line above the galleries, with the data the JS needs: data-pb-inbox-count (the notice number) and
    data-pb-inbox-tips (JSON {group: [tooltip, ...]} in tile order; set as title text, never as HTML)."""
    v = view_result if isinstance(view_result, dict) else {}
    drafts, noinfo = len(v.get("drafts") or []), len(v.get("noinfo") or [])
    if drafts:
        text = plural(drafts, "draft") + " waiting. Click a tile to preview it, then Put into form (or Open next)."
    else:
        text = "No drafts waiting. New LoRA files show up here after ↻ or the tab's Refresh."
    if noinfo:
        text += " %s waiting for info (no .civitai.info file yet)." % plural(noinfo, "LoRA")
    if any(len(v.get(g) or []) > MAX_TILES for g in GROUPS):
        text += " Showing the newest %d per group." % MAX_TILES
    tips = {g: [tile_tip(t) for t in (tiles.get(g) or [])] for g in GROUPS} if isinstance(tiles, dict) else {}
    return ('<div class="pb-inbox-note" data-pb-inbox-count="%d" data-pb-inbox-tips="%s">%s</div>'
            % (count_value if isinstance(count_value, int) else 0,
               html.escape(json.dumps(tips, ensure_ascii=True), quote=True), html.escape(text)))


def baseline_message(add_all, n):
    if add_all:
        return "%s added to the drafts." % plural(n, "LoRA")
    return "OK: only LoRA files added from now on become drafts (%s left out; still in the LoRA list)." % plural(
        n, "LoRA")


ASK_AGAIN_LABEL = "Ask the first-scan question again"


def ask_again_message(n):
    if n:
        return ("The first-scan question is back (%s no longer left out): choose an answer above the LoRA list."
                % plural(n, "LoRA"))
    return "⚠ No LoRAs were left out by the first-scan answer; nothing to ask again."


def dismiss_message(rel, n):
    if n:
        return "Dismissed `%s` (Show dismissed → Restore brings it back)." % md_code(rel)
    return "⚠ `%s` is not a waiting draft." % md_code(rel) if rel else "⚠ Choose a draft first (click its tile)."


def dismiss_all_message(n):
    if n:
        return "Dismissed %s (Show dismissed → Restore brings one back)." % plural(n, "draft")
    return "⚠ No drafts shown to dismiss."


def restore_message(rel, ok):
    if ok:
        return "Restored `%s` to the drafts." % md_code(rel)
    return "⚠ `%s` is not a dismissed draft." % md_code(rel) if rel else "⚠ Choose a dismissed draft first (click its tile)."


def md_code(text):
    """`text` safe inside a Markdown code span of the status line (backticks would end it)."""
    return (text if isinstance(text, str) else "").replace("`", "'")
