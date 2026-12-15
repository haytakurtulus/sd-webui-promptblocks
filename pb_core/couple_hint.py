"""Management tab warning "⚠ Creates N Forge Couple region lines" (design notes 54.7 / 54.10 item 2).

Body of POST /promptblocks/couple_lines (pure, no WebUI imports). promptblocks_30_tab.js sends the form's
CURRENT Text and sub-block rows plus the raw "Couple Separator" value it read from the txt2img Forge Couple
widget (the same DOM read the preview uses); the server adds the "Region marker in blocks" setting. The line
count is engine.couple_lines (the engine's own break rule; ~ / % tokens are not expanded). Forge Couple not
on the page -> the JS sends no request, so no warning. Settings -> PromptBlocks "Forge Couple integration" off
-> the route answers with no warnings (owner decision 2026-12-15: the engine line rule applies only with it on).
"""
from . import couple, engine

MAX_TEXT_CHARS = 20000  # defensive: longer texts are not counted (no warning)
MAX_SUB_ROWS = 20  # defensive: the form has subs.MAX_SUBS rows; anything beyond this is ignored


def text_line(count):
    """The warning under the Text box for `count` lines; "" below 2."""
    return f"⚠ Creates {count} Forge Couple region lines" if count >= 2 else ""


def sub_line(name, count):
    """The warning for one sub-block row; "" below 2. A row without a name is called by its number."""
    return f"⚠ Sub-block {name} creates {count} Forge Couple region lines" if count >= 2 else ""


def _count(text, separator, marker):
    if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
        return 1
    return engine.couple_lines(text, separator, marker)


def hint_response(separator, text, sub_rows, marker=None, enabled=True):
    """{"text": str, "subs": [str, ...]} for the form: `separator` = the raw Couple Separator textbox value
    (converted with couple.couple_separator, so "\\n" / blank -> a new line); not text -> no warnings at all.
    `sub_rows`: list of {"name", "text"} (the form's rows in order; empty rows and non-dict entries give no
    line). `marker`: the region marker setting (None / blank / not text = unset). `enabled`: the "Forge
    Couple integration" setting; off -> no warnings at all. Only lines for 2 or more Couple lines are
    listed. Never raises."""
    empty = {"text": "", "subs": []}
    if enabled is not True or not isinstance(separator, str):
        return empty
    try:
        sep = couple.couple_separator(separator)
        marker = marker.strip() or None if isinstance(marker, str) else None
        out = {"text": text_line(_count(text, sep, marker)), "subs": []}
        rows = sub_rows if isinstance(sub_rows, list) else []
        for i, row in enumerate(rows[:MAX_SUB_ROWS]):
            if not isinstance(row, dict):
                continue
            name = row.get("name")
            name = name.strip() if isinstance(name, str) and name.strip() else f"#{i + 1}"
            line = sub_line(name, _count(row.get("text"), sep, marker))
            if line:
                out["subs"].append(line)
        return out
    except Exception:
        return empty
