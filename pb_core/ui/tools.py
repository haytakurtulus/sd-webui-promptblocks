"""TOOLS under "More actions" (section 50: nested Block / Category / Backups / Check all blocks): Duplicate,
Rename, Delete, Rename category, Backups / Restore, Check all blocks.

Two-step confirms (Delete, Restore, Rename category merge) keep their key in a gr.State; the key holds the
data the warning was about, so no reset event is needed (section 23a fix 1).

Duplicate, Rename and Delete act on the LOADED block (gr.State loaded_block, shown as "Editing: name" above the
form; section 50), never on the Name field: the Name field is only for Save (CLAUDE.md 2b).
"""
import gradio as gr

from .. import browser, bulk, guard, health, parser, storage, subrows, subs, suggest
from ..text import plural
from .common import category_names, chance_preview, hint_values, out, signal
from .form import form_load, form_reload
from .groups import CAT_RENAME_OUTPUTS, FORM_OUTPUTS, HINT_OUTPUTS, RENAME_OUTPUTS, RESTORE_OUTPUTS, form_fields


# Status of Rename / Delete while no block is loaded (a new, never saved form).
NOTHING_LOADED = ("No block is open: click a block in the browser first (Rename / Delete act on the block shown "
                  "as *Editing*).")


def on_duplicate(loaded, form_name):
    # Outputs: DUPLICATE_OUTPUTS (editing, name, status, pending_delete, pending_subs, new_name,
    # loaded_block, form_epoch). Inputs: DUPLICATE_INPUTS (loaded_block, name).
    # The copy's name comes from the loaded block; a new (never saved) form has none, so its Name field
    # is used. All other form fields (incl. thumbnail and sub-block rows) are left as they are. The form
    # becomes a NEW form (loaded_block None, Editing line "New block"): it differs from the blank form, so
    # it is modified, which is correct (a block switch saves the copy, like Save). Delete / Rename no
    # longer target the original.
    blocks = storage.load_blocks()
    n = loaded or form_name
    copy = subrows.duplicate_name(n, blocks)
    source = (n or "").strip() or "this form"
    msg = (f"Duplicate of `{source}`: Name set to `{copy}`. Edit anything, then press **Save** to "
           f"create the new block (the original stays unchanged).")
    return guard.editing_line(None), copy, msg, None, None, "", None, signal("dirty")


def on_delete(n, pending):
    # Outputs: FORM_OUTPUTS (pending_delete is part of it). Inputs: DELETE_INPUTS (loaded_block, pending_delete):
    # `n` is the loaded block, never the Name field. A successful delete blanks the form (loaded_block None).
    def keep(msg, pending_value=None):
        return out(FORM_OUTPUTS, ("status", msg), ("pending_delete", pending_value))

    n = (n or "").strip()
    if not n:
        return keep(NOTHING_LOADED)
    blocks = storage.load_blocks()
    if n not in blocks:
        return keep(f"No block named `{n}`.")
    # Every delete asks twice (section 33 B); a used block's message lists its warnings.
    # The confirm key names the block AND the data the warning was about: it stays valid as
    # long as both are unchanged (no event has to reset it), a change asks again.
    key = repr((n, guard.data_key(blocks)))
    if pending != key:
        return keep(suggest.delete_confirm_message(blocks, n), key)
    del blocks[n]
    storage.save_blocks(blocks)
    storage.delete_thumb(n)
    browser.remove_placeholders(n, storage.tile_cache_dir())
    return form_load(blocks, None, f"Deleted `{n}`.")


def on_rename(old, new, form_name):
    # Outputs: RENAME_OUTPUTS (editing, status, new_name, name, loaded_block). Inputs: RENAME_INPUTS
    # (loaded_block, new_name, name): `old` is the loaded block, never the Name field.
    # The rename is saved data; the form is left as it is (with any edits). loaded_block (and the
    # Editing line) follow the renamed block, and so does a Name field showing the old name (so the
    # form is not "modified" by the rename alone). The hint lines need no refresh (no category / slot
    # count changes).
    def fail(msg):
        return out(RENAME_OUTPUTS, ("status", msg))

    old, new = (old or "").strip(), (new or "").strip()
    if not old:
        return fail(NOTHING_LOADED)
    blocks = storage.load_blocks()
    if old not in blocks:
        return fail(f"No block named `{old}`.")
    if not parser.is_valid_name(new):
        return fail(f"Invalid new name: `{new}`")
    if new in blocks:
        return fail(f"A block named `{new}` already exists.")

    blocks[new] = blocks.pop(old)
    # ~old and ~old.sub, in block texts and sub-block texts.
    blocks, updated = subs.rename_block_refs(blocks, old, new)
    storage.save_blocks(blocks)
    storage.rename_thumb(old, new)
    browser.remove_placeholders(old, storage.tile_cache_dir())

    msg = f"Renamed `{old}` → `{new}`."
    if updated:
        msg += f" Updated references in: {', '.join(sorted(updated))}."
    name_update = new if (form_name or "").strip() == old else gr.update()
    return guard.editing_line(new), msg, "", name_update, new


def on_cat_rename(old, new, pending, loaded, touched, *vals):
    # Outputs: CAT_RENAME_OUTPUTS. Inputs: CAT_RENAME_INPUTS (cat_from, cat_to, pending_cat_rename,
    # loaded_block, thumb_touched, then FORM_INPUTS).
    # A merge (To already exists) needs a second press with the same plan. An unmodified form
    # whose block was moved or rewritten (%Old -> %New) is reloaded from disk. A modified form is
    # left as it is, except that a Category field showing the old name follows the rename (so a
    # later save does not move the block back) and the chance line is recomputed; if its texts
    # were rewritten on disk, the status warns.
    # The merge confirm is NOT reset by From / To change events (section 23a fix 1: a late
    # change event of To used to cancel the first press); the key holds From, To and both
    # counts, so a different plan asks again anyway.
    f = form_fields(vals)

    def keep(msg, pending_value=None):
        return out(CAT_RENAME_OUTPUTS, ("status", msg), ("pending_cat_rename", pending_value))

    blocks = storage.load_blocks()
    check = bulk.check_category_rename(blocks, old, new)
    if check["error"]:
        return keep(check["error"])
    old, new = check["old"], check["new"]
    if check["merge"]:
        key = repr((old, new, check["moved"], check["existing"]))
        if pending != key:
            return keep(check["warning"], key)
    modified = guard.is_modified(blocks, loaded, vals, touched)
    new_blocks, moved, rewritten = bulk.rename_category(blocks, old, new)
    storage.save_blocks(new_blocks)
    if check["merge"]:
        msg = (f"Merged `{old}` ({plural(len(moved), 'block')}) into `{new}` "
               f"(now {bulk.category_size(new_blocks, new)} blocks).")
    else:
        msg = (f"Renamed category `{old}` → `{new}` "
               f"({plural(len(moved), 'block')}).")
    if rewritten:
        msg += (f" Rewrote `{parser.CATEGORY_SYMBOL}{old}` → `{parser.CATEGORY_SYMBOL}{new}` in: "
                + ", ".join(rewritten) + ".")
    choices = category_names(new_blocks)
    if loaded is not None and (loaded in rewritten or loaded in moved):
        if not modified:
            # Unmodified form of a changed block: show the saved version.
            return (msg + f" The form shows the updated `{loaded}`.", None,
                    gr.update(choices=choices, value=None), "", *form_reload(new_blocks, loaded))
        if loaded in rewritten:
            msg += (f" ⚠ The open form (changes kept) still shows `{parser.CATEGORY_SYMBOL}{old}` "
                    f"in its texts; change it to `{parser.CATEGORY_SYMBOL}{new}` before saving, or "
                    f"press Reload.")
    form_c = (f["category"] or "").strip()
    if form_c == old:
        cat_update = gr.update(choices=choices, value=new)
        form_c = new
    else:
        cat_update = gr.update(choices=choices)
    # Hint lines from the form as shown now (its Category may just have followed the rename).
    hints = hint_values(list(dict(f, category=form_c).values()), new_blocks)
    return out(CAT_RENAME_OUTPUTS, ("status", msg), ("pending_cat_rename", None), ("category", cat_update),
               ("chance", chance_preview(f["name"], form_c, f["weight"], f["active"])),
               ("cat_from", gr.update(choices=choices, value=None)), ("cat_to", ""),
               *zip(HINT_OUTPUTS, hints))


def on_restore(file_name, pending):
    # Outputs: RESTORE_OUTPUTS (FORM_OUTPUTS, pending_restore, backups_dd). Inputs: RESTORE_INPUTS.
    # First press asks for confirmation, second press (same backup, same current data) restores.
    # The key is (backup file, guard.data_key(current blocks)): choosing another backup or saving
    # anything in between asks again, without any reset events (section 23a fix 1). After a
    # restore the form is cleared like New (the selected block may not exist in the restored data).
    def keep(msg, pending_value=None, backups_update=None):
        return out(RESTORE_OUTPUTS, ("status", msg), ("pending_restore", pending_value),
                   ("backups_dd", backups_update or gr.update()))

    if not file_name:
        return keep("Select a backup in the *Backups* dropdown first.")
    entry = next((e for e in storage.list_backups() if e["file"] == file_name), None)
    if entry is None:
        return keep(f"Backup `{file_name}` no longer exists.",
                    backups_update=gr.update(choices=storage.backup_choices(), value=None))
    if entry["count"] is None:
        return keep(f"Backup from {entry['time']} cannot be read; nothing restored.")
    # Section 49 A: an unreadable blocks.json gets a key from its size + mtime (guard.restore_key).
    key, now = guard.restore_key(file_name)
    if pending != key:
        what = (f"replaces all current blocks ({now} now); the current state is backed up first" if now is not None
                else "replaces the unreadable blocks.json; a copy of it is kept as blocks.broken-….json next to it")
        return keep(f"⚠ Restore the backup from {entry['time']} ({plural(entry['count'], 'block')})? This {what}. "
                    f"**Press Restore backup again to confirm.**", key)
    try:
        blocks = storage.restore_backup(file_name)
    except ValueError as e:
        return keep(f"Restore failed: {e}")
    previous = ("The previous state was backed up first (see *Backups*)." if now is not None
                else "The unreadable file was kept as blocks.broken-….json in the data folder.")
    msg = (f"Restored the backup from {entry['time']} "
           f"({plural(len(blocks), 'block')}). {previous}")
    return (*form_load(blocks, None, msg), None, gr.update(choices=storage.backup_choices(), value=None))


# Design notes 54.10 item 2: (active = Couple installed and integration on, marker) values or callables, set by scripts/promptblocks.py through
# ui.set_couple_source(); read on every health check.
_couple_source = (False, None)


def set_couple_source(installed=None, marker=None):
    global _couple_source
    _couple_source = (installed, marker)


def _couple_context():
    # (installed: bool, marker: str | None); any error -> (False, None): no couple_lines findings.
    try:
        installed, marker = (v() if callable(v) else v for v in _couple_source)
        return bool(installed), marker if isinstance(marker, str) else None
    except Exception:
        return False, None


def on_health():
    # Outputs: HEALTH_OUTPUTS (status, health_md, health_acc). Read-only (saved data + thumbnail
    # folder); the report accordion is opened when it is filled.
    try:
        blocks = storage.load_blocks()
    except storage.BlocksFileError as e:  # section 49 A: the message already names the file and the way back
        msg = f"⚠ Health check failed: {e}"
        return msg, msg, gr.update(open=True)
    except Exception as e:
        msg = f"Health check failed: blocks.json cannot be read ({type(e).__name__}: {e})."
        return msg, msg, gr.update(open=True)
    installed, marker = _couple_context()
    findings = health.report(blocks, health.thumb_names(), couple=installed, marker=marker)
    count = len(blocks) if isinstance(blocks, dict) else 0
    return (health.summary_line(findings), health.format_report(findings, count),
            gr.update(open=True))
