"""Per-block Forge Couple switch (design notes section 56 / 56.1, step 1: data field + pure decision logic).

Pure Python, no WebUI / gradio imports. Step 2: wired into generate.process (two passes, p.script_args
rewrite / restore, "PromptBlocks couple" infotext) and preview.preview_response. Step 3: the tab's "Forge
Couple" panel (to_form / from_form / snapshot_value via subrows.COUPLE_FIELDS; panel_shown / parse_categories for
the Settings list "Categories with Forge Couple settings").

Block field "couple" (optional, omitted from JSON at its default "Leave"):
    {"enable": false}                                                     Off
    {"enable": true, "direction": "horizontal" | "vertical",
     "background": null | "first" | "last", "background_weight": float}   On
Internal values as couple.py / regions.py: direction "horizontal" / "vertical", background None / "first" /
"last". background_weight: Couple's "Global Effect Weight" slider range 0.1 .. 1.0, default 0.5
(lib_couple/ui.py couple_ui; couple.WEIGHT_*). A hand-edited On without direction / background / weight
gets Couple's defaults (Horizontal, None, 0.5); any other unreadable value counts as Leave (normalize_couple
never raises; broken() lets the health check report it).

Decision rules (owner decisions D2 / D3 / E1 / E2, section 56.1): see decide().
"""
from dataclasses import dataclass, field

from . import couple, engine, regions

FIELD = "couple"

LEAVE, ON, OFF = "leave", "on", "off"            # decision actions
MODE_LEAVE, MODE_ON, MODE_OFF = "Leave", "On", "Off"  # form radio values (step 3)
MODES = (MODE_LEAVE, MODE_ON, MODE_OFF)

DIRECTIONS = tuple(couple.DIRECTIONS.values())    # ("horizontal", "vertical")
BACKGROUNDS = regions.BACKGROUNDS                 # (None, "first", "last")
DEFAULT_DIRECTION = couple.DIRECTIONS["Horizontal"]
DEFAULT_BACKGROUND = None
WEIGHT_MIN, WEIGHT_MAX, WEIGHT_DEFAULT = couple.WEIGHT_MIN, couple.WEIGHT_MAX, couple.WEIGHT_DEFAULT

# Form labels are Couple's own UI labels (Tile Direction / Global Effect radios).
DIRECTION_CHOICES = tuple(couple.DIRECTIONS)      # ("Horizontal", "Vertical")
BACKGROUND_CHOICES = tuple(couple.BACKGROUNDS)    # ("None", "First Line", "Last Line")

_MISSING = object()


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _weight_ok(value):
    return _is_number(value) and WEIGHT_MIN - 1e-9 <= float(value) <= WEIGHT_MAX + 1e-9


def _round_weight(value):
    return round(float(value), 2)


# ---- data field ----

def normalize_couple(value):
    """Stored "couple" value -> canonical dict ({"enable": False} or {"enable": True, "direction",
    "background", "background_weight"}) or None (Leave: missing, or not readable). Never raises."""
    try:
        if not isinstance(value, dict):
            return None
        enable = value.get("enable", _MISSING)
        if not isinstance(enable, bool):
            return None
        if not enable:
            return {"enable": False}
        direction = value.get("direction", DEFAULT_DIRECTION)
        background = value.get("background", DEFAULT_BACKGROUND)
        weight = value.get("background_weight", WEIGHT_DEFAULT)
        if direction not in DIRECTIONS or background not in BACKGROUNDS or not _weight_ok(weight):
            return None
        return {"enable": True, "direction": direction, "background": background,
                "background_weight": _round_weight(weight)}
    except Exception:
        return None


def block_couple(block):
    """The block's normalised couple setting, or None (Leave / no dict). Never raises."""
    return normalize_couple(block.get(FIELD)) if isinstance(block, dict) else None


def broken(block):
    """True when the block has a "couple" key whose value is not readable (it counts as Leave)."""
    return isinstance(block, dict) and FIELD in block and block_couple(block) is None


def set_block_couple(block, value):
    """New block dict with FIELD set to normalize_couple(value); None / unreadable removes the key (Leave,
    the old JSON shape). The input is not modified."""
    block = dict(block)
    norm = normalize_couple(value)
    if norm is None:
        block.pop(FIELD, None)
    else:
        block[FIELD] = norm
    return block


def problem(value):
    """Why a value given for saving is not a valid couple setting (str), or None when it is valid. None
    (Leave) is valid."""
    if value is None:
        return None
    if not isinstance(value, dict):
        return "Forge Couple setting must be an object"
    if not isinstance(value.get("enable"), bool):
        return "Forge Couple setting needs enable true / false"
    if not value["enable"]:
        return None
    if value.get("direction", DEFAULT_DIRECTION) not in DIRECTIONS:
        return f"Forge Couple direction must be one of: {', '.join(DIRECTION_CHOICES)}"
    if value.get("background", DEFAULT_BACKGROUND) not in BACKGROUNDS:
        return f"Forge Couple Global Effect must be one of: {', '.join(BACKGROUND_CHOICES)}"
    if not _weight_ok(value.get("background_weight", WEIGHT_DEFAULT)):
        return f"Forge Couple Global Effect Weight must be a number from {WEIGHT_MIN} to {WEIGHT_MAX}"
    return None


# ---- form values (step 3) ----

def to_form(value):
    """Stored value -> (mode, direction label, background label, weight) for the form: mode "Leave" / "On"
    / "Off"; Leave / Off show Couple's defaults in the hidden On fields."""
    norm = normalize_couple(value)
    if norm is None:
        return MODE_LEAVE, couple.DIRECTION_LABELS[DEFAULT_DIRECTION], couple.BACKGROUND_LABELS[None], WEIGHT_DEFAULT
    if not norm["enable"]:
        return MODE_OFF, couple.DIRECTION_LABELS[DEFAULT_DIRECTION], couple.BACKGROUND_LABELS[None], WEIGHT_DEFAULT
    return (MODE_ON, couple.DIRECTION_LABELS[norm["direction"]], couple.BACKGROUND_LABELS[norm["background"]],
            norm["background_weight"])


def from_form(mode, direction, background, weight):
    """Form values -> (stored value or None for Leave, error str or None). Direction / background /
    weight are checked only for "On" (hidden fields of Leave / Off are ignored). The weight may be a
    number or numeric text; it is rounded to 2 decimals."""
    if mode == MODE_LEAVE or mode is None:
        return None, None
    if mode == MODE_OFF:
        return {"enable": False}, None
    if mode != MODE_ON:
        return None, f"Forge Couple: unknown setting {mode!r} (Leave / On / Off)"
    if direction not in couple.DIRECTIONS:
        return None, f"Forge Couple: Tile Direction must be one of: {', '.join(DIRECTION_CHOICES)}"
    if background not in couple.BACKGROUNDS:
        return None, f"Forge Couple: Global Effect must be one of: {', '.join(BACKGROUND_CHOICES)}"
    w = weight
    if isinstance(w, str):
        try:
            w = float(w.strip())
        except ValueError:
            w = None
    if not _weight_ok(w):
        return None, f"Forge Couple: Global Effect Weight must be a number from {WEIGHT_MIN} to {WEIGHT_MAX}"
    return {"enable": True, "direction": couple.DIRECTIONS[direction],
            "background": couple.BACKGROUNDS[background], "background_weight": _round_weight(w)}, None


def snapshot_value(mode, direction, background, weight):
    """Comparable value of the form's Forge Couple panel for the "modified" check (guard.form_snapshot): the
    from_form value (None = Leave; hidden On fields of Leave / Off do not count), or a tuple of the raw
    values when they are not valid (such a form is modified; Save reports the error)."""
    value, err = from_form(mode, direction, background, weight)
    if err:
        return ("invalid", mode, direction, background, weight)
    return value


# ---- panel visibility (section 56 D5 / E3) ----

def parse_categories(value):
    """The "Categories with Forge Couple settings" setting -> list of names in order, stripped, without empty
    entries and duplicates; a leading category symbol ("%PPose") is dropped. `value`: the list the settings
    page stores, or a comma-separated text (configs saved before it was a list). Anything else -> [], items
    that are not text are skipped. Names are case-sensitive, like categories everywhere."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        return []
    found = []
    for part in value:
        if not isinstance(part, str):
            continue
        name = part.strip()
        if name.startswith("%"):
            name = name[1:].strip()
        if name and name not in found:
            found.append(name)
    return found


def category_choices(blocks, stored=()):
    """Choices of the settings list: every category of `blocks` plus the `stored` names (a stored category that
    has no block any more must stay a valid choice), sorted. Never raises on JSON-shaped input."""
    names = set(parse_categories(stored))
    if isinstance(blocks, dict):
        for block in blocks.values():
            category = block.get("category") if isinstance(block, dict) else None
            if isinstance(category, str) and category.strip():
                names.add(category)
    return sorted(names)


def panel_shown(category, categories, stored=None, mode=None):
    """Whether the tab shows the "Forge Couple" panel (owner decision E3; promptblocks_30_tab.js applies the
    same rule in the browser): the form's Category is one of `categories` (parse_categories), OR the loaded
    block has a stored setting (`stored`: its raw / normalised "couple" value), OR the form's Mode is not
    Leave (a value the user set is never hidden). The panel is only hidden, never emptied: its fields are
    always loaded and saved."""
    cat = category.strip() if isinstance(category, str) else ""
    if cat and cat in (categories or ()):
        return True
    if normalize_couple(stored) is not None:
        return True
    return mode in (MODE_ON, MODE_OFF)


def label(value):
    """Short text of a setting: "On (Horizontal, First Line, 0.5)", "Off" or "Leave"."""
    norm = normalize_couple(value)
    if norm is None:
        return MODE_LEAVE
    if not norm["enable"]:
        return MODE_OFF
    return (f'{MODE_ON} ({couple.DIRECTION_LABELS[norm["direction"]]}, '
            f'{couple.BACKGROUND_LABELS[norm["background"]]}, {norm["background_weight"]:g})')


# ---- decision ----

NOTE_INTEGRATION_OFF = "Forge Couple integration is off (Settings -> PromptBlocks): block Couple settings ignored."
NOTE_NO_COUPLE = "Forge Couple not found or not readable: block Couple settings ignored."
NOTE_TILE = "Forge Couple Tile mode is on: block Couple settings ignored."
NOTE_TEMPLATE_LINES = ("The prompt has its own Couple lines ({pieces} pieces): block Couple settings ignored;"
                       " set Forge Couple by hand.")
NOTE_MODE = ("Forge Couple is enabled in {mode} mode: ~{block} asks for Basic mode, not switched"
             " (your {mode} setup is kept).")
WARN_CONFLICT = "Blocks ask for different Forge Couple settings: ~{block} wins ({chosen}); ignored: {others}."
WARN_LINES = ("~{block} asks for Forge Couple, but the prompt has {count} line(s) (needs {needed}):"
              " Couple not switched on.")
WARN_IMAGES = ("One Forge Couple decision per Generate (from image 1): image(s) {images} would decide"
               " differently.")


@dataclass
class Decision:
    """Result of decide().
    action: "leave" (do not touch Couple's args) | "on" | "off".
    block: the deciding block's name (None for leave).
    couple: that block's normalised setting (None for leave).
    args: keyword arguments for couple.replace_args (None for leave).
    settings: the region settings (couple.parse_args settings shape) Couple runs with after the decision:
      for expand_positive(couple=...); None when Couple will not give regions.
    changed: True when the args differ from the panel's (a rewrite is needed).
    warnings / notes: problem texts / information texts (ASCII)."""
    action: str = LEAVE
    block: str = None
    couple: dict = None
    args: dict = None
    settings: dict = None
    changed: bool = False
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)


def used_settings(uses, blocks):
    """[(block name, normalised setting)] of the blocks in `uses` (engine uses records, any depth; a
    sub-block / slot use counts for its block) that have a couple setting, first use order, each block
    once."""
    seen, found = set(), []
    for u in uses or ():
        name = u.get("block") if isinstance(u, dict) else None
        if not isinstance(name, str) or name in seen:
            continue
        seen.add(name)
        value = block_couple(blocks.get(name)) if isinstance(blocks, dict) else None
        if value is not None:
            found.append((name, value))
    return found


def _settings_on(panel, value):
    return {"separator": panel["separator"], "background": value["background"], "direction": value["direction"],
            "mode": "basic", "hires": not panel["disable_hr"], "common_parser": panel["common_parser"]}


def decide(panel, template, uses, blocks, *, integration=True):
    """The Couple decision for ONE image (section 56).

    `panel`: couple.parse_panel_args() / read_panel() panel dict (None: Couple not installed / unreadable).
    `template`: the positive prompt as typed (before expansion). `uses`: the engine uses records of that
    image's final positive prompt. `blocks`: the blocks dict. `integration`: the "Forge Couple integration"
    PromptBlocks setting (False -> always leave).

    Rules, in order:
      - integration off -> leave, settings None (+ note when a used block has a setting);
      - no used block with a setting -> leave (no note; settings = the panel's own, panel_settings);
      - no panel -> leave + note;
      - panel Tile mode ("Enable Tile Mode" on, enabled or not: Couple's Tile path is decided in setup())
        -> leave + note;
      - E2: the template itself has 2+ Couple pieces (engine.template_pieces with the panel's separator)
        -> leave + note;
      - D3: any used block with On wins (leftmost in use order); other On blocks with different settings
        -> warning. Panel ENABLED in Advanced / Mask -> leave + note (the user's setup is not overridden);
        a disabled panel is switched on in Basic (D2: mode forced to Basic). Separator, Compatibility and
        Common Prompts stay from the panel;
      - Off only when no used block says On: Couple disabled (any mode).
    The caller still has to apply check_lines() to an "on" result with the expansion's structure."""
    found = used_settings(uses, blocks)
    if not integration:
        return Decision(notes=[NOTE_INTEGRATION_OFF] if found else [])
    if not found:
        return Decision(settings=couple.panel_settings(panel))
    if not isinstance(panel, dict):
        return Decision(notes=[NOTE_NO_COUPLE])
    leave = couple.panel_settings(panel)
    if panel.get("use_tile"):
        return Decision(settings=leave, notes=[NOTE_TILE])
    pieces = engine.template_pieces(template if isinstance(template, str) else "", panel["separator"])
    if pieces > 1:
        return Decision(settings=leave, notes=[NOTE_TEMPLATE_LINES.format(pieces=pieces)])

    ons = [(n, v) for n, v in found if v["enable"]]
    if ons:
        name, value = ons[0]
        warnings = []
        others = [f"~{n} {label(v)}" for n, v in ons[1:] if v != value]
        if others:
            warnings.append(WARN_CONFLICT.format(block=name, chosen=label(value), others=", ".join(others)))
        if panel["enable"] and panel["mode"] != couple.BASIC:
            return Decision(settings=leave, warnings=warnings,
                            notes=[NOTE_MODE.format(mode=panel["mode"], block=name)])
        args = {"enable": True, "direction": value["direction"], "background": value["background"],
                "background_weight": value["background_weight"]}
        changed = not (panel["enable"] and panel["mode"] == couple.BASIC
                       and panel["direction"] == value["direction"] and panel["background"] == value["background"]
                       and abs(panel["background_weight"] - value["background_weight"]) < 1e-9)
        return Decision(ON, name, value, args, _settings_on(panel, value), changed, warnings)

    name, value = found[0]
    return Decision(OFF, name, value, {"enable": False}, None, bool(panel["enable"]))


def check_lines(decision, structure):
    """`decision` after the minimum-line rule: an "on" decision whose final expansion `structure`
    (expansion.expand_positive(couple=decision.settings).structure) is not kind "regions" (fewer lines
    than Couple needs: 3 with a Global Effect line, 2 without) becomes leave + warning, so Couple does
    not invalidate / interrupt the generation. Other decisions are returned unchanged."""
    if decision.action != ON:
        return decision
    if isinstance(structure, dict) and structure.get("kind") == "regions":
        return decision
    needed = 2 if decision.couple["background"] is None else 3
    count = len(structure.get("lines") or ()) if isinstance(structure, dict) else 1
    if isinstance(structure, dict) and isinstance(structure.get("needed"), int):
        needed = structure["needed"]
    return Decision(block=decision.block, warnings=list(decision.warnings)
                    + [WARN_LINES.format(block=decision.block, count=count, needed=needed)],
                    notes=list(decision.notes))


def _same(a, b):
    return (a.action, a.args if a.action != LEAVE else None) == (b.action, b.args if b.action != LEAVE else None)


def job_decision(decisions):
    """E1: ONE decision per Generate, from image 0. `decisions`: the per-image decisions in image order.
    Returns (decisions[0], warning str or None); the warning lists (1-based) the images whose own
    decision differs (action or Couple args). Empty input -> (Decision(), None)."""
    decisions = list(decisions or ())
    if not decisions:
        return Decision(), None
    first = decisions[0]
    differ = [str(i + 1) for i, d in enumerate(decisions[1:], 1) if not _same(first, d)]
    return first, (WARN_IMAGES.format(images=", ".join(differ)) if differ else None)


def same(a, b):
    """True when two decisions would run Couple the same way (action and Couple args)."""
    return _same(a, b)


# ---- wiring helpers (step 2: generate / preview) ----

INFOTEXT_KEY = "PromptBlocks couple"
PREVIEW_PREFIX = "\U0001f500 Forge Couple: "
WARN_SHIFT = ("Switching Forge Couple changed the picks of image 1 (blocks with Couple settings now: {now});"
              " Couple runs with the settings of ~{block}.")
WARN_HIRES_BATCH = ("Forge Couple switched on with Hires. fix, Batch count > 1 and Compatibility on: Forge Couple"
                    " skips batches 2+ in the first pass (it does not reset its hires flag between batches)."
                    " Use Batch size instead, or turn Compatibility off.")


def acted(decision):
    """True when the decision rewrites Couple's args (action on / off and different from the panel)."""
    return decision is not None and decision.action in (ON, OFF) and bool(decision.changed)


def summary(decision):
    """Short text of an acting decision, e.g. "on by ~Duo (Horizontal, First Line, 0.5)" / "off by ~Solo";
    None when the decision does not act (acted() False). Used for the "PromptBlocks couple" infotext value
    and the preview line."""
    if not acted(decision):
        return None
    if decision.action == OFF:
        return f"off by ~{decision.block}"
    text = label(decision.couple)  # "On (Horizontal, First Line, 0.5)"
    return f"on by ~{decision.block} {text[len(MODE_ON) + 1:]}"


def effective_reading(reading, decision):
    """The couple.Reading Couple will actually run with after an acting `decision` (for couple.warnings and
    the region settings): On -> Basic settings of the decision; Off -> no settings (Couple disabled).
    A decision that does not act -> `reading` unchanged."""
    if not acted(decision):
        return reading
    if decision.action == ON:
        return couple.Reading(dict(decision.settings), None, False, couple.BASIC)
    return couple.Reading(None, "Forge Couple switched off by a block", False)


def panel_from_payload(payload):
    """The preview JS's "couple" object (keys enable, compatibility, mode, separator, direction, background,
    optional background_weight (default 0.5), use_tile, common_parser) -> couple.PanelReading via
    couple.parse_panel_args (the same validation as at Generate). Not a dict -> PANEL_NOT_INSTALLED."""
    if not isinstance(payload, dict):
        return couple.PANEL_NOT_INSTALLED
    args = [None] * couple.ARG_COUNT
    args[couple.I_ENABLE] = payload.get("enable")
    args[couple.I_DISABLE_HR] = payload.get("compatibility", True)
    args[couple.I_MODE] = payload.get("mode")
    args[couple.I_SEPARATOR] = payload.get("separator")
    args[couple.I_DIRECTION] = payload.get("direction")
    args[couple.I_BACKGROUND] = payload.get("background")
    args[couple.I_WEIGHT] = payload.get("background_weight", WEIGHT_DEFAULT)
    args[couple.I_COMMON_PARSER] = payload.get("common_parser", couple.COMMON_OFF)
    args[couple.I_USE_TILE] = bool(payload.get("use_tile"))
    return couple.parse_panel_args(args)
