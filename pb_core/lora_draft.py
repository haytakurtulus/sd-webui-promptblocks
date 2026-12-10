"""'Create from LoRA' in the management tab, step 2 (design notes section 47, "Step 2 design"): the pure part.

No gradio, no WebUI imports. The LoRA folders and Forge's alias table are not known here: the WebUI side
(scripts/promptblocks.py: `shared.cmd_opts.lora_dir` plus Forge Neo's `lora_dirs`, the in-memory networks
tables) hands them in once through set_source(); the devtools preview servers hand in their fake folder the
same way. Several folders (section 51): a LoRA keeps its path RELATIVE TO ITS FOLDER as identity; the same
relative path in two folders is listed once, from the first folder.

What is here:
  set_source / source_roots / source_root / source_aliases   the injection point (values or callables)
  choice_label / dropdown_choices             LoRA dropdown: label = relative path + used marks, value = path
  read_draft / redraft                        one LoRA read (only listed files) -> kind, reason, draft
  draft_form                                  draft -> management form dict (subrows.blank_form layout)
  banner_html / preview_html / status lines   every text shown, file names and draft text HTML-escaped
  load_preview_image / image_data_uri         the LoRA preview image (never raises)

Nothing here writes a file. The thumbnail of a draft is only saved by the form's normal Save path.
"""
import base64
import html
import io
import os

from . import lora_info, subrows

FORM_IMAGE_PX = 512     # the preview image put into the form's Thumbnail (Save makes the 128 px thumbnail)
PREVIEW_IMAGE_PX = 192  # the image inside the accordion's preview
MAX_IMAGE_PIXELS = 64 * 1024 * 1024  # bigger preview images are skipped (decompression bomb guard)

USED = " (used)"
USED_VIA_ALIAS = " (used via alias)"
SAME_NAME_TWICE = " (same name twice)"

BANNER_TEMPLATE = "⚙ Draft from LoRA {file} — auto-generated, not reviewed yet. Check it and press Save."
PUT_MESSAGE = "Draft from the LoRA put into the form (not saved yet): check it, then press Save."
NO_FOLDER = "The LoRA folder is not known (Forge did not report one)."

_SOURCE = {"root": None, "aliases": None}


# ---------------------------------------------------------------- injection point

def set_source(root=None, aliases=None):
    """Where the LoRA files are: `root` a folder path, a list of folder paths (section 51: Forge Neo's
    [lora_dir, *lora_dirs], in that order) or a callable returning either; `aliases` a dict
    {file stem: alias} or a callable returning one (Forge's networks tables change on a rescan, so the
    WebUI side passes callables). Called once by scripts/promptblocks.py (and by the devtools servers)."""
    _SOURCE["root"] = root
    _SOURCE["aliases"] = aliases


def _value(v):
    try:
        return v() if callable(v) else v
    except Exception:  # a broken WebUI lookup must not break the tab
        return None


def _one_root(root):
    # A folder path as a non-empty string, or None.
    try:
        root = os.fspath(root) if root is not None else None
    except TypeError:
        return None
    return root if isinstance(root, str) and root and "\0" not in root else None


def _folder_key(root):
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(root)))
    except (OSError, ValueError, TypeError):
        return os.path.normcase(root)


def _isdir(root):
    try:
        return os.path.isdir(root)
    except (OSError, ValueError, TypeError):
        return False


def clean_roots(value):
    """Section 51: the LoRA folders of `value` (a path, or a list / tuple of paths) as strings, in order:
    broken entries dropped, duplicates (same realpath, case-insensitive on Windows) dropped, folders that do not
    exist (or are no folder) skipped. If NONE of them exists, all (deduplicated) are kept, so one missing folder
    behaves as before section 51 ("No LoRA files in <folder>"). Never raises."""
    items = list(value) if isinstance(value, (list, tuple)) else [value]
    roots, keys = [], set()
    for item in items:
        root = _one_root(item)
        if root is None:
            continue
        key = _folder_key(root)
        if key in keys:
            continue
        keys.add(key)
        roots.append(root)
    existing = [r for r in roots if _isdir(r)]
    return existing or roots


def forge_roots(cmd_opts):
    """Section 51: the LoRA folders of Forge's command line options, the way its built-in Lora extension lists them
    (sd_forge_lora/networks.py): `lora_dir`, then every `lora_dirs` entry (Forge Neo `--lora-dirs`; old Forge has
    no such attribute -> only lora_dir). Raw values; set_source cleans them (clean_roots). Never raises."""
    try:
        extra = getattr(cmd_opts, "lora_dirs", None)
        extra = list(extra) if isinstance(extra, (list, tuple)) else []
        return [getattr(cmd_opts, "lora_dir", None), *extra]
    except Exception:
        return []


def source_roots():
    """Section 51: every injected LoRA folder (clean_roots), [] if none. Never raises."""
    return clean_roots(_value(_SOURCE["root"]))


def source_root():
    """The first LoRA folder as a string, or None. Never raises."""
    roots = source_roots()
    return roots[0] if roots else None


def roots_of(root):
    """The folders of an explicit `root` argument (a path or a list of paths; None -> the injected ones)."""
    return source_roots() if root is None else clean_roots(root)


def folders_text(roots):
    """The folders for texts that name "the folder": joined with "; " (a path may contain ", ")."""
    return "; ".join(roots_of(roots) if roots else [])


def source_aliases():
    """{stem: alias} (string pairs only), {} if none. Never raises."""
    aliases = _value(_SOURCE["aliases"])
    if not isinstance(aliases, dict):
        return {}
    return {k: v for k, v in list(aliases.items()) if isinstance(k, str) and isinstance(v, str)}


# ---------------------------------------------------------------- dropdown

def choice_label(entry):
    """Dropdown label of one lora_info.list_loras entry: the relative path, then " (used)" (a block uses
    the file stem) or " (used via alias)" (blocks use only the alias), then " (same name twice)"."""
    entry = entry if isinstance(entry, dict) else {}
    path = entry.get("path") if isinstance(entry.get("path"), str) else ""
    used = entry.get("used_by") if isinstance(entry.get("used_by"), list) else []
    via = entry.get("used_via_alias") if isinstance(entry.get("used_via_alias"), list) else []
    label = path
    if used:
        label += USED_VIA_ALIAS if via and set(via) >= set(used) else USED
    if entry.get("duplicate_stem") is True:
        label += SAME_NAME_TWICE
    return label


def dropdown_choices(entries):
    """[(label, relative path)] for gr.Dropdown, in the list's order; entries without a path are skipped."""
    return [(choice_label(e), e["path"]) for e in entries if isinstance(e, dict) and isinstance(e.get("path"), str)
            and e["path"]] if isinstance(entries, list) else []


def list_entries(blocks, root=None, aliases=None):
    """lora_info.list_loras over the injected folders (or `root`: a path or a list of paths), with the injected
    aliases (or `aliases`). Section 51: the folders are listed in order and merged; a relative path already
    listed from an earlier folder is skipped; every entry gets its folder as entry["root"] (internal: where its
    file is read); "duplicate_stem" is counted over the merged list (Forge loads one file per stem across all
    folders). Sorted by path like list_loras."""
    roots = roots_of(root)
    aliases = source_aliases() if aliases is None else aliases
    merged, seen = [], set()
    for folder in roots:
        for entry in lora_info.list_loras(folder, blocks, aliases):
            if entry["path"] in seen:
                continue
            seen.add(entry["path"])
            entry["root"] = folder
            merged.append(entry)
    if len(roots) > 1:
        stem_count = {}
        for entry in merged:
            stem_count[entry["stem"]] = stem_count.get(entry["stem"], 0) + 1
        for entry in merged:
            entry["duplicate_stem"] = stem_count[entry["stem"]] > 1
        merged.sort(key=lambda e: (e["path"].lower(), e["path"]))
    return merged


def current_choices(blocks):
    """Dropdown choices for the injected folder now."""
    return dropdown_choices(list_entries(blocks))


def find_entry(entries, rel):
    """The list entry whose path is exactly `rel`, or None. Only listed files are ever read: the dropdown
    value comes from the browser and Gradio 4.40 does not check it against the choices."""
    if not isinstance(rel, str) or not rel or not isinstance(entries, list):
        return None
    return next((e for e in entries if isinstance(e, dict) and e.get("path") == rel), None)


def entry_file(root, entry):
    """Absolute path of a list entry below `root`, or None if it would leave `root`. Checked on the path
    text (not realpath): list_loras follows symlinked folders, whose files really live elsewhere."""
    try:
        base = os.path.abspath(root)
        path = os.path.normpath(os.path.join(base, *entry["path"].split("/")))
        if path == base or os.path.commonpath([base, path]) != base:
            return None
        return path
    except (TypeError, ValueError, KeyError, OSError, AttributeError):
        return None


# ---------------------------------------------------------------- draft

def entry_path(entry, root=None):
    """Section 51: absolute path of a list_entries entry inside ITS folder (entry["root"]; without one, the first
    of `root` / the injected folders), or None if it would leave that folder (entry_file)."""
    if not isinstance(entry, dict):
        return None
    folder = entry.get("root")
    if not isinstance(folder, str) or not folder:
        roots = roots_of(root)
        folder = roots[0] if roots else None
    return entry_file(folder, entry) if folder else None


def read_draft(rel, blocks, root=None, aliases=None):
    """Read ONE LoRA (`rel` = a dropdown value) and draft a block from it against `blocks`.
    `root`: a folder, a list of folders, or None (the injected ones).
    {"ok", "error", "rel", "path", "entry", "info", "kind", "reason", "draft"}; ok False with a short
    English error when there is no folder, the value is not a listed LoRA, or the file is gone. Never raises."""
    result = {"ok": False, "error": "", "rel": rel if isinstance(rel, str) else "", "path": None,
              "entry": None, "info": None, "kind": "unknown", "reason": "", "draft": None}
    roots = roots_of(root)
    if not roots:
        result["error"] = NO_FOLDER
        return result
    if not isinstance(rel, str) or not rel:
        result["error"] = "Choose a LoRA first."
        return result
    entry = find_entry(list_entries(blocks, roots, aliases), rel)
    path = entry_path(entry, roots) if entry else None
    if path is None:
        result["error"] = "This LoRA is not in the LoRA folder any more. Press ↻ to refresh the list."
        return result
    info = lora_info.read_lora(path)
    if not info.get("file_ok"):
        result["error"] = "This LoRA file cannot be read any more. Press ↻ to refresh the list."
        return result
    kind, reason = lora_info.classify(info)
    result.update(ok=True, path=path, entry=entry, info=info, kind=kind, reason=reason)
    return redraft(result, blocks)


def redraft(result, blocks):
    """The same read LoRA drafted against other `blocks` (e.g. after an auto-save added a block, so the
    drafted name stays unique). Returns a new result dict."""
    result = dict(result) if isinstance(result, dict) else {"ok": False, "error": "Nothing to draft."}
    if result.get("ok"):
        entry = result.get("entry") if isinstance(result.get("entry"), dict) else {}
        result["draft"] = lora_info.draft_block(result.get("info"), result.get("kind"), blocks,
                                                duplicate_stem=entry.get("duplicate_stem") is True)
    else:
        result["draft"] = None
    return result


def _str(value):
    return value if isinstance(value, str) else ""


def draft_form(draft, count=subrows.ROW_COUNT):
    """Management form dict (subrows.blank_form layout) of a NEW block from `draft`: Name, Category, Text,
    LoRA from the draft; weight 1, active, no slot, no sub-blocks, no bans, no ADetailer text. A missing /
    broken draft gives the blank form; a missing category stays empty (None, like New)."""
    form = subrows.blank_form(count)
    draft = draft if isinstance(draft, dict) else {}
    form["name"] = _str(draft.get("name"))
    form["category"] = _str(draft.get("category")) or None
    form["text"] = _str(draft.get("text"))
    form["lora"] = _str(draft.get("lora"))
    return form


# ---------------------------------------------------------------- texts (HTML, everything escaped)

def banner_text(rel):
    return BANNER_TEMPLATE.format(file=_str(rel) or "?")


def banner_html(rel, serial):
    """The draft marker of the form. `serial` makes every Put a new element (the JS hides the element
    when the form is saved or replaced, see promptblocks_30_tab.js)."""
    return ('<div class="pb-draft-banner" role="note" data-pb-draft="%s">%s</div>'
            % (html.escape(str(serial), quote=True), html.escape(banner_text(rel))))


def preview_placeholder(root, count):
    """The preview's text before a LoRA is chosen. `root`: a folder or a list of folders (section 51: all of
    them are named, folders_text)."""
    folders = folders_text(root) if root else ""
    if not folders:
        return '<div class="pb-lora-preview-msg">%s</div>' % html.escape(NO_FOLDER)
    if not count:
        return ('<div class="pb-lora-preview-msg">No LoRA files (*.safetensors) in %s. Press ↻ after adding '
                'some.</div>' % html.escape(folders))
    return ('<div class="pb-lora-preview-msg">Choose a LoRA to see the draft. Nothing is saved until you put it '
            'into the form and press Save.</div>')


def _row(label, value_html):
    return '<div class="pb-lp-row"><span class="pb-lp-label">%s</span> %s</div>' % (html.escape(label), value_html)


def preview_html(result, image_uri=None):
    """Read-only preview of read_draft's result: kind + reason, drafted name / category / text / LoRA, the
    notes (⚠ lines) and the preview image (a data: URI from image_data_uri, or none)."""
    result = result if isinstance(result, dict) else {}
    if not result.get("ok"):
        return '<div class="pb-lora-preview-msg pb-lp-error">⚠ %s</div>' % html.escape(
            _str(result.get("error")) or "Nothing to show.")
    draft = result.get("draft") if isinstance(result.get("draft"), dict) else {}
    esc = lambda v: html.escape(_str(v))  # noqa: E731
    parts = ['<div class="pb-lora-preview">']
    if isinstance(image_uri, str) and image_uri.startswith("data:image/"):
        parts.append('<img class="pb-lp-image" alt="LoRA preview" src="%s">' % html.escape(image_uri, quote=True))
    parts.append('<div class="pb-lp-file" title="%s">%s</div>' % (esc(result.get("rel")), esc(result.get("rel"))))
    parts.append(_row("Kind:", "<b>%s</b> — %s" % (esc(result.get("kind")), esc(result.get("reason")))))
    parts.append(_row("Name:", "<code>%s</code>" % esc(draft.get("name"))))
    category = _str(draft.get("category"))
    parts.append(_row("Category:", "<code>%s</code>" % esc(category) if category else "<i>choose one yourself</i>"))
    lora = _str(draft.get("lora"))
    parts.append(_row("LoRA:", "<code>%s</code>" % esc(lora) if lora else "<i>none</i>"))
    text = _str(draft.get("text"))
    parts.append(_row("Text:", ""))
    parts.append('<pre class="pb-lp-text">%s</pre>' % esc(text) if text else '<div><i>empty</i></div>')
    notes = [n for n in draft.get("notes", []) if isinstance(n, str)] if isinstance(draft.get("notes"), list) else []
    if notes:
        parts.append('<ul class="pb-lp-notes">%s</ul>' % "".join("<li>⚠ %s</li>" % html.escape(n) for n in notes))
    parts.append("</div>")
    return "".join(parts)


# ---------------------------------------------------------------- preview image

def load_preview_image(path, max_px=FORM_IMAGE_PX):
    """The image at `path` as an RGB / RGBA PIL image no larger than max_px x max_px, or None if there is
    none, it is broken or it is too big. Never raises."""
    if not isinstance(path, str) or not path:
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            if w <= 0 or h <= 0 or w * h > MAX_IMAGE_PIXELS:
                return None
            im.draft("RGB", (max_px, max_px))  # JPEG: decode at a reduced size
            img = im.convert("RGBA" if "A" in im.getbands() or im.mode == "P" else "RGB")
        img.thumbnail((max_px, max_px))
        return img
    except Exception:  # missing, truncated, not an image, decompression bomb warning turned error, ...
        return None


def image_data_uri(img, max_px=PREVIEW_IMAGE_PX):
    """A small WebP data: URI of a PIL image for the HTML preview, or None. Never raises."""
    if img is None:
        return None
    try:
        small = img.copy()
        small.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        small.save(buf, format="WEBP", quality=80)
        return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None
