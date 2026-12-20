"""Response bodies of the extension's GET routes (pure: no gradio, no WebUI).

scripts/promptblocks.py only registers the route; the browser devtools servers use the same function.
"""
from . import couple_switch, parser, storage, subrows, weights


def category_chances(blocks):
    """{name: fraction} of every active block in its own category (weights.chances per category): the
    chance of a `%Category` pick before bans. Only text categories count, as in the prompt syntax;
    everything else is missing (= 0)."""
    cats = {b["category"] for b in blocks.values()
            if isinstance(b, dict) and isinstance(b.get("category"), str) and b["category"]}
    found = {}
    for c in cats:
        found.update(weights.chances(blocks, c))
    return found


def api_blocks(blocks, thumb_mtime):
    """"blocks" of GET /promptblocks/blocks: every dict entry (broken hand-edited ones are left out) with
    the raw fields, overlaid by the normalised ones: `active`, `thumb_v` (thumb_mtime(name)), slot / subs,
    `lora`, `couple` (section 56: normalised, left out at Leave / when unreadable), and (section 44) `weight` = the effective weight, `chance` = the fraction of `%Category` picks
    in the block's category (0 when inactive or without a category)."""
    chances = category_chances(blocks)
    return {n: {**_without_couple(b), "active": weights.is_active(b), "thumb_v": thumb_mtime(n),
                **subrows.api_block_slots(b), **subrows.api_block_lora(b), **_api_couple(b),
                "weight": weights.block_weight(b), "chance": chances.get(n, 0)}
            for n, b in blocks.items() if isinstance(b, dict)}


def _without_couple(block):
    return {k: v for k, v in block.items() if k != couple_switch.FIELD}


def _api_couple(block):
    # Section 56: the normalised "couple" setting; missing (Leave) or unreadable -> no key.
    value = couple_switch.block_couple(block)
    return {} if value is None else {couple_switch.FIELD: value}


# Section 56 step 3: the "Categories with Forge Couple settings" setting, as a callable returning the category names
# (set by scripts/promptblocks.py through set_couple_categories_source; read on every request, so a changed
# setting needs no restart). None / any error -> [] (no Forge Couple panel for any category).
_couple_categories_source = None


def set_couple_categories_source(source):
    global _couple_categories_source
    _couple_categories_source = source


def couple_categories():
    """The category names whose blocks show the tab's Forge Couple panel (list of str; [] on any error)."""
    try:
        value = _couple_categories_source() if callable(_couple_categories_source) else []
    except Exception:
        return []
    return [c for c in value if isinstance(c, str)] if isinstance(value, (list, tuple)) else []


def blocks_response(blocks, thumb_mtime=None):
    """Whole body of GET /promptblocks/blocks. `couple_categories` (section 56): the setting's category names,
    read by promptblocks_30_tab.js for the visibility of the form's Forge Couple panel. `thumb_mtime`: callable
    name -> mtime or None; default: one listing of the thumbnail folder (storage.thumb_mtimes) instead of a
    file check per block."""
    if thumb_mtime is None:
        thumb_mtime = storage.thumb_mtimes().get
    return {
        "block_symbol": parser.BLOCK_SYMBOL,
        "category_symbol": parser.CATEGORY_SYMBOL,
        "name_pattern": parser.NAME_PATTERN,
        "sub_separator": parser.SUB_SEPARATOR,
        "slot_draw_separator": parser.SLOT_DRAW_SEPARATOR,
        "blocks": api_blocks(blocks, thumb_mtime),
        "couple_categories": couple_categories(),
    }


def blocks_body(load=None, thumb_mtime=None):
    """GET /promptblocks/blocks with the blocks of `load()` (default storage.load_blocks). When blocks.json
    cannot be read (storage.BlocksFileError, section 49 A) the body has the normal shape with no blocks plus
    `error` (the message), so the page's JS keeps working (empty popup) instead of getting a 500."""
    try:
        blocks = (load or storage.load_blocks)()
    except storage.BlocksFileError as e:
        return {**blocks_response({}, thumb_mtime), "error": str(e)}
    return blocks_response(blocks, thumb_mtime)
