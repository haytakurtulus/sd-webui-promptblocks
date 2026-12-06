"""'Create from LoRA' in the management tab, step 2 (design notes section 47, "Step 2 design"): the pure part.

No gradio, no WebUI imports. The LoRA folder and Forge's alias table are not known here: the WebUI side
(scripts/promptblocks.py: `shared.cmd_opts.lora_dir`, the in-memory networks tables) hands them in once
through set_source(); the devtools preview servers hand in their fake folder the same way.

What is here:
  set_source / source_root / source_aliases   the injection point (values or callables, read at call time)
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
    """Where the LoRA files are: `root` a folder path or a callable returning one; `aliases` a dict
    {file stem: alias} or a callable returning one (Forge's networks tables change on a rescan, so the
    WebUI side passes callables). Called once by scripts/promptblocks.py (and by the devtools servers)."""
    _SOURCE["root"] = root
    _SOURCE["aliases"] = aliases


def _value(v):
    try:
        return v() if callable(v) else v
    except Exception:  # a broken WebUI lookup must not break the tab
        return None


def source_root():
    """The LoRA folder as a string, or None. Never raises."""
    root = _value(_SOURCE["root"])
    try:
        root = os.fspath(root) if root is not None else None
    except TypeError:
        return None
    return root if isinstance(root, str) and root and "\0" not in root else None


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
    """lora_info.list_loras over the injected folder (or `root`), with the injected aliases (or `aliases`)."""
    root = source_root() if root is None else root
    aliases = source_aliases() if aliases is None else aliases
    return lora_info.list_loras(root, blocks, aliases) if root else []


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

def read_draft(rel, blocks, root=None, aliases=None):
    """Read ONE LoRA (`rel` = a dropdown value) and draft a block from it against `blocks`.
    {"ok", "error", "rel", "path", "entry", "info", "kind", "reason", "draft"}; ok False with a short
    English error when there is no folder, the value is not a listed LoRA, or the file is gone. Never raises."""
    result = {"ok": False, "error": "", "rel": rel if isinstance(rel, str) else "", "path": None,
              "entry": None, "info": None, "kind": "unknown", "reason": "", "draft": None}
    root = source_root() if root is None else root
    if not root:
        result["error"] = NO_FOLDER
        return result
    if not isinstance(rel, str) or not rel:
        result["error"] = "Choose a LoRA first."
        return result
    entry = find_entry(list_entries(blocks, root, aliases), rel)
    path = entry_file(root, entry) if entry else None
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
    """The preview's text before a LoRA is chosen."""
    if not root:
        return '<div class="pb-lora-preview-msg">%s</div>' % html.escape(NO_FOLDER)
    if not count:
        return ('<div class="pb-lora-preview-msg">No LoRA files (*.safetensors) in %s. Press ↻ after adding '
                'some.</div>' % html.escape(root))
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
