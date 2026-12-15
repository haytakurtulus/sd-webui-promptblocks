"""Forge Couple region constants (design notes section 52): the background values and the "region" record
key. Pure Python, no WebUI imports. The region expansion itself is engine.expand_lines (design notes 54.6,
step 3c); this module only keeps the shared names it and couple.py use.
"""

FIRST = "first"
LAST = "last"
BACKGROUNDS = (None, FIRST, LAST)
REGION_KEY = "region"


def common_index(n_lines, background):
    """Index of the common line among `n_lines` pieces for `background` (None when there is none)."""
    if background == FIRST:
        return 0
    if background == LAST:
        return n_lines - 1
    return None
