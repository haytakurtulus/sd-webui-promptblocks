"""Reading Forge Couple's settings for region expansion (design notes section 52, step B).

Pure Python, no WebUI imports: the caller passes the WebUI objects in (`p` with `scripts` / `script_args`)
and every access is defensive. Based on Forge Couple 7.1.0 (Haoming02/sd-forge-couple):

- Script title "Forge Couple" (scripts/forge_couple.py, ForgeCouple.title), file scripts/forge_couple.py.
- Its ui() returns 17 components, so p.script_args[args_from:args_to] is (lib_couple/ui.py, couple_ui return):
  0 enable, 1 disable_hr ("Compatibility": Couple is off during the hires pass), 2 mode ("Basic" /
  "Advanced" / "Mask"), 3 separator (text), 4 direction ("Horizontal" / "Vertical"), 5 background ("None" /
  "First Line" / "Last Line"), 6 background weight, 7 mapping, 8 common parser, 9 common debug,
  10 def_in_prompt, 11-16 tile args (img2img Tile tab: 11 = "Enable Tile Mode"; None in txt2img).
- Separator rule (scripts/forge_couple.py, after_extra_networks_activate): "\\n" -> newline, "\\t" -> space,
  then a blank result -> newline. The prompt is split on that exact string; every piece is a region.
- Tile mode (lib_couple/tile_funcs.py, calculate_tiles): Enable and "Enable Tile Mode" both on; Couple then
  rewrites the prompt per tile itself and skips its normal region logic.
- Common Prompts (arg 8, the "Syntax" radio "off" / "{ }" / "< >", default "{ }", lib_couple/ui.py lines
  178-180): for "{ }" / "< >" Couple rewrites the prompt with parse_common_prompt (scripts/forge_couple.py
  lines 107-130, called at lines 168-172) BEFORE it splits it on the separator (line 178). A definition
  "{key: value}" (regex rf"{op}([^{op}{cs}]+?):([^{op}{cs}]+?){cs}", line 115) may contain new lines, so
  a definition that spans the separator changes the lines Couple sees (WARN_COMMON).

Only Basic mode gives regions (section 52 spec v1). Everything else -> None plus a reason.
"""
import re
from collections import namedtuple

from . import regions as region_rules

TITLE = "Forge Couple"
FILENAME = "forge_couple.py"
ARG_COUNT = 17

BASIC = "Basic"
MODES = (BASIC, "Advanced", "Mask")
DIRECTIONS = {"Horizontal": "horizontal", "Vertical": "vertical"}
BACKGROUNDS = {"None": None, "First Line": region_rules.FIRST, "Last Line": region_rules.LAST}
COMMON_OFF = "off"
COMMON_PARSERS = ("{ }", "< >")  # the values for which Couple parses Common Prompts (forge_couple.py line 168)

# settings: dict or None. reason: why there are no regions (None when settings is set, or Couple is not
# installed). warn: True when the reason is a problem worth one console line (unreadable / unexpected
# arguments); False for normal states (Couple disabled, not Basic, Tile mode), which go to debug output.
# mode (section 52 step D): Couple's mode ("Basic" / "Advanced" / "Mask") when Couple is enabled for this
# generation outside Tile mode and the mode is known; None otherwise.
Reading = namedtuple("Reading", "settings reason warn mode", defaults=(None,))
NOT_INSTALLED = Reading(None, None, False)


def couple_separator(text):
    """Forge Couple's own separator rule (scripts/forge_couple.py, after_extra_networks_activate)."""
    separator = text.replace("\\n", "\n").replace("\\t", " ")
    if not separator.strip():
        separator = "\n"
    return separator


def common_parser(value):
    """Couple's Common Prompts "Syntax" value normalised: "{ }" / "< >" as given, anything else "off"
    (Couple parses only for those two values, scripts/forge_couple.py line 168)."""
    return value if value in COMMON_PARSERS else COMMON_OFF


def _is_flag(value):
    # Gradio checkboxes give bool; an API call may give 0 / 1. Couple itself tests truthiness.
    return isinstance(value, (bool, int))


def parse_args(args):
    """Forge Couple's script args (list / tuple, or a dict with the keys "enable", "disable_hr", "mode",
    "separator", "direction", "background", optional "use_tile" and "common_parser" (default "off"))
    -> Reading.

    Regions only for an enabled Couple in Basic mode outside Tile mode: settings = {"separator": str,
    "background": None | "first" | "last", "direction": "horizontal" | "vertical", "mode": "basic",
    "hires": bool (False when Couple's Compatibility toggle switches it off during the hires pass;
    information only: PromptBlocks uses the regions for the hires prompts either way),
    "common_parser": "off" | "{ }" | "< >" (Couple's Common Prompts Syntax, arg 8; common_parser())}.
    Never raises."""
    try:
        if isinstance(args, dict):
            enable, disable_hr, mode = args["enable"], args["disable_hr"], args["mode"]
            separator, direction, background = args["separator"], args["direction"], args["background"]
            use_tile = args.get("use_tile")
            parser_value = args.get("common_parser", COMMON_OFF)
        elif isinstance(args, (list, tuple)):
            if len(args) != ARG_COUNT:
                return Reading(None, f"Forge Couple sent {len(args)} arguments, expected {ARG_COUNT}", True)
            enable, disable_hr, mode, separator, direction, background = args[:6]
            use_tile = args[11]
            parser_value = args[8]
        else:
            return Reading(None, f"Forge Couple arguments not readable ({type(args).__name__})", True)

        if not _is_flag(enable):
            return Reading(None, f"unexpected Forge Couple Enable value {enable!r}", True)
        if not enable:
            return Reading(None, "Forge Couple is not enabled", False)
        if not _is_flag(disable_hr):
            return Reading(None, f"unexpected Forge Couple Compatibility value {disable_hr!r}", True)
        if mode not in MODES:
            return Reading(None, f"unexpected Forge Couple mode {mode!r}", True)
        if use_tile:
            return Reading(None, "Forge Couple Tile mode (no PromptBlocks regions)", False)
        if mode != BASIC:
            return Reading(None, f"Forge Couple {mode} mode (PromptBlocks regions: Basic mode only)", False,
                           mode)
        if not isinstance(separator, str):
            return Reading(None, f"unexpected Forge Couple separator {separator!r}", True)
        if direction not in DIRECTIONS:
            return Reading(None, f"unexpected Forge Couple direction {direction!r}", True)
        if background not in BACKGROUNDS:
            return Reading(None, f"unexpected Forge Couple background {background!r}", True)
        return Reading({
            "separator": couple_separator(separator),
            "background": BACKGROUNDS[background],
            "direction": DIRECTIONS[direction],
            "mode": "basic",
            "hires": not disable_hr,
            "common_parser": common_parser(parser_value),
        }, None, False, mode)
    except Exception as e:
        return Reading(None, f"Forge Couple arguments not readable ({type(e).__name__}: {e})", True)


# ---- raw panel reading and argument rewrite (design notes section 56, per-block Couple switch) ----

# Couple's own UI values (lib_couple/ui.py couple_ui): Tile Direction radio, Global Effect radio, Global
# Effect Weight slider (minimum 0.1, maximum 1.0, step 0.1, value 0.5; Couple itself uses
# max(0.1, weight), scripts/forge_couple.py process_before_every_sampling).
DIRECTION_LABELS = {v: k for k, v in DIRECTIONS.items()}      # "horizontal" -> "Horizontal"
BACKGROUND_LABELS = {v: k for k, v in BACKGROUNDS.items()}    # None -> "None", "first" -> "First Line"
WEIGHT_MIN = 0.1
WEIGHT_MAX = 1.0
WEIGHT_STEP = 0.1
WEIGHT_DEFAULT = 0.5

# Indexes into Couple's 17 script args (see the module docstring).
I_ENABLE, I_DISABLE_HR, I_MODE, I_SEPARATOR, I_DIRECTION, I_BACKGROUND, I_WEIGHT = range(7)
I_COMMON_PARSER = 8
I_USE_TILE = 11

# panel: dict or None; reason / warn as Reading; span: (args_from, args_to) of Couple's slice in
# p.script_args (None when not read from a `p`).
PanelReading = namedtuple("PanelReading", "panel reason warn span", defaults=(None,))
PANEL_NOT_INSTALLED = PanelReading(None, None, False)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_panel_args(args):
    """Forge Couple's 17 script args (list / tuple) -> PanelReading with the panel's settings EVEN WHEN
    Enable is off (section 56: the per-block switch keeps the panel's separator, Compatibility and Common
    Prompts when it switches Couple on). panel = {"enable": bool, "disable_hr": bool, "mode": "Basic" |
    "Advanced" | "Mask" (Couple's own value), "separator": str (converted with couple_separator),
    "separator_raw": the text as typed, "direction": "horizontal" | "vertical", "background": None |
    "first" | "last", "background_weight": float, "common_parser": common_parser() value, "use_tile": bool
    (args[11] "Enable Tile Mode"; None in txt2img -> False)}. Unexpected values -> panel None, warn True.
    parse_args() and read() are unchanged. Never raises."""
    try:
        if not isinstance(args, (list, tuple)):
            return PanelReading(None, f"Forge Couple arguments not readable ({type(args).__name__})", True)
        if len(args) != ARG_COUNT:
            return PanelReading(None, f"Forge Couple sent {len(args)} arguments, expected {ARG_COUNT}", True)
        enable, disable_hr, mode, separator, direction, background, weight = args[:7]
        if not _is_flag(enable):
            return PanelReading(None, f"unexpected Forge Couple Enable value {enable!r}", True)
        if not _is_flag(disable_hr):
            return PanelReading(None, f"unexpected Forge Couple Compatibility value {disable_hr!r}", True)
        if mode not in MODES:
            return PanelReading(None, f"unexpected Forge Couple mode {mode!r}", True)
        if not isinstance(separator, str):
            return PanelReading(None, f"unexpected Forge Couple separator {separator!r}", True)
        if direction not in DIRECTIONS:
            return PanelReading(None, f"unexpected Forge Couple direction {direction!r}", True)
        if background not in BACKGROUNDS:
            return PanelReading(None, f"unexpected Forge Couple background {background!r}", True)
        if not _is_number(weight):
            return PanelReading(None, f"unexpected Forge Couple background weight {weight!r}", True)
        return PanelReading({
            "enable": bool(enable),
            "disable_hr": bool(disable_hr),
            "mode": mode,
            "separator": couple_separator(separator),
            "separator_raw": separator,
            "direction": DIRECTIONS[direction],
            "background": BACKGROUNDS[background],
            "background_weight": float(weight),
            "common_parser": common_parser(args[I_COMMON_PARSER]),
            "use_tile": bool(args[I_USE_TILE]),
        }, None, False)
    except Exception as e:
        return PanelReading(None, f"Forge Couple arguments not readable ({type(e).__name__}: {e})", True)


def panel_settings(panel):
    """The region settings (parse_args() settings shape) the raw `panel` gives as it is: a dict for an
    enabled Basic panel outside Tile mode, else None."""
    if not isinstance(panel, dict) or not panel.get("enable") or panel.get("use_tile") or panel.get("mode") != BASIC:
        return None
    return {"separator": panel["separator"], "background": panel["background"], "direction": panel["direction"],
            "mode": "basic", "hires": not panel["disable_hr"], "common_parser": panel["common_parser"]}


def replace_args(script_args, span, *, enable, direction=None, background=None, background_weight=None):
    """NEW script args (same type as `script_args`: tuple or list) with Couple's slice `span` = (args_from,
    args_to) rewritten; every other script's args are the same objects (section 56; p.script_args is a
    tuple, so it must be replaced, not item-assigned).
    enable False: only Enable is set to False. enable True: Enable True, mode "Basic", Tile Direction /
    Global Effect as Couple's UI labels of the internal `direction` ("horizontal" | "vertical") /
    `background` (None | "first" | "last"), Global Effect Weight `background_weight` (float). The
    separator, Compatibility, Common Prompts and Tile args stay as they are.
    Raises ValueError / TypeError for a bad span or value (callers pass the read span)."""
    if not isinstance(script_args, (list, tuple)):
        raise TypeError("script_args must be a list or tuple")
    start, end = span
    if any(isinstance(x, bool) or not isinstance(x, int) for x in (start, end)):
        raise TypeError("span must be two ints")
    if not (0 <= start <= end <= len(script_args)) or end - start != ARG_COUNT:
        raise ValueError(f"span {span!r} is not a Forge Couple slice of {ARG_COUNT} args")
    if not isinstance(enable, bool):
        raise TypeError("enable must be a bool")
    part = list(script_args[start:end])
    part[I_ENABLE] = enable
    if enable:
        if direction not in DIRECTION_LABELS:
            raise ValueError(f"bad direction {direction!r}")
        if background not in BACKGROUND_LABELS:
            raise ValueError(f"bad background {background!r}")
        if not _is_number(background_weight):
            raise TypeError("background_weight must be a number")
        part[I_MODE] = BASIC
        part[I_DIRECTION] = DIRECTION_LABELS[direction]
        part[I_BACKGROUND] = BACKGROUND_LABELS[background]
        part[I_WEIGHT] = float(background_weight)
    new = list(script_args[:start]) + part + list(script_args[end:])
    return tuple(new) if isinstance(script_args, tuple) else new


def _is_couple(script):
    try:
        if script.title() == TITLE:
            return True
    except Exception:
        pass
    filename = getattr(script, "filename", None)
    if isinstance(filename, str):
        return filename.replace("\\", "/").rsplit("/", 1)[-1] == FILENAME
    return False


def find_script(p):
    """Forge Couple's script object among p.scripts.alwayson_scripts (by title, else by file name), or
    None. Never raises."""
    try:
        for s in getattr(getattr(p, "scripts", None), "alwayson_scripts", None) or []:
            if _is_couple(s):
                return s
    except Exception:
        pass
    return None


def installed(runners):
    """True when Forge Couple's script is among the alwayson_scripts of any of the given ScriptRunners
    (e.g. WebUI's scripts_txt2img / scripts_img2img; None entries are skipped). Used by the health check's
    couple_lines finding (design notes 54.10 item 2). Never raises."""
    try:
        for runner in runners or ():
            for s in getattr(runner, "alwayson_scripts", None) or []:
                if _is_couple(s):
                    return True
    except Exception:
        pass
    return False


def read(p):
    """Reading for the generation `p`: NOT_INSTALLED when Couple's script is not found (silent), else
    parse_args() of p.script_args[args_from:args_to]. Never raises."""
    script = find_script(p)
    if script is None:
        return NOT_INSTALLED
    try:
        start, end = script.args_from, script.args_to
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (start, end)):
            return Reading(None, "Forge Couple argument range not readable", True)
        all_args = p.script_args
        if not isinstance(all_args, (list, tuple)) or not (0 <= start <= end <= len(all_args)):
            return Reading(None, "Forge Couple arguments not found in the script args", True)
        return parse_args(list(all_args[start:end]))
    except Exception as e:
        return Reading(None, f"Forge Couple arguments not readable ({type(e).__name__}: {e})", True)


def read_panel(p):
    """PanelReading for the generation `p` (section 56): PANEL_NOT_INSTALLED when Couple's script is not
    found, else parse_panel_args() of p.script_args[args_from:args_to] with span = (args_from, args_to).
    Never raises."""
    script = find_script(p)
    if script is None:
        return PANEL_NOT_INSTALLED
    try:
        start, end = script.args_from, script.args_to
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (start, end)):
            return PanelReading(None, "Forge Couple argument range not readable", True)
        all_args = p.script_args
        if not isinstance(all_args, (list, tuple)) or not (0 <= start <= end <= len(all_args)):
            return PanelReading(None, "Forge Couple arguments not found in the script args", True)
        return parse_panel_args(list(all_args[start:end]))._replace(span=(start, end))
    except Exception as e:
        return PanelReading(None, f"Forge Couple arguments not readable ({type(e).__name__}: {e})", True)


# ---- console warnings (section 52 step D) ----
# ASCII, without the "[PromptBlocks] " prefix (the caller adds it). Each distinct text is printed at most
# once per Forge session (generate.warn_once).

# ADetailer's setting "Sort bounding boxes by" (shared.opts key "ad_bbox_sortby", choices BBOX_SORTBY in
# ADetailer adetailer/args.py line 266 / ADetailer-Neo lib_adetailer/args.py line 283; registered with
# default "None" in scripts/!adetailer.py line 1015 / scripts/adetailer.py line 891; read per detection with
# opts.data.get("ad_bbox_sortby", "None") in sort_bboxes, scripts/!adetailer.py line 603 /
# scripts/adetailer.py line 517).
AD_SORT_OPTION = "ad_bbox_sortby"
AD_SORT_DEFAULT = "None"
AD_SORT_LEFT_TO_RIGHT = "Position (left to right)"

WARN_MODE = ("Forge Couple {mode} mode: PromptBlocks regions only work in Basic mode;"
             " blocks are picked for the whole prompt.")
WARN_VERTICAL = ("Basic Vertical: per-face ADetailer routing needs Horizontal;"
                 " ADetailer texts go to every face.")
WARN_SORT = ("ADetailer 'Sort bounding boxes by' is '{value}': faces may get the wrong character's"
             " ADetailer text. Fix: Settings -> ADetailer -> Sort bounding boxes by -> "
             + AD_SORT_LEFT_TO_RIGHT + ".")
WARN_BATCH = ("Forge Couple uses only the first prompt of a batch for its regions;"
              " images 2+ may not match their lines.")
WARN_COMMON = ("Forge Couple Common Prompts ({syntax}): a definition spans the Couple separator; Couple"
               " rewrites it before splitting the prompt, so regions may shift. Keep each definition on"
               " one line.")


def _ascii(value):
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def batch_differs(expanded, batch_size):
    """True when some batch (consecutive slices of `batch_size` prompts) holds prompts that differ from the
    batch's first one: Forge Couple builds the regions of the whole batch from that first prompt
    (after_extra_networks_activate: kwargs["prompts"][0], prompts = p.prompts of the batch). An unreadable
    or < 2 batch size -> False."""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 2:
        return False
    expanded = list(expanded or ())
    for start in range(0, len(expanded), batch_size):
        chunk = expanded[start:start + batch_size]
        if any(x != chunk[0] for x in chunk[1:]):
            return True
    return False


def common_spans_separator(settings, prompts):
    """True when Couple's Common Prompts parser is on ("{ }" / "< >") and some prompt has a definition
    (Couple's own regex, scripts/forge_couple.py line 115: opening bracket, key, ":", value, closing
    bracket, no bracket of that syntax in between) whose text contains the separator."""
    syntax = settings.get("common_parser")
    sep = settings.get("separator")
    if syntax not in COMMON_PARSERS or not isinstance(sep, str) or not sep:
        return False
    op, cs = (re.escape(b) for b in syntax.split(" "))
    pattern = re.compile(rf"{op}([^{op}{cs}]+?):([^{op}{cs}]+?){cs}")
    for prompt in prompts or ():
        if isinstance(prompt, str) and any(sep in m.group(0) for m in pattern.finditer(prompt)):
            return True
    return False


def warnings(reading, templates=(), expanded=(), batch_size=None, ad_text=False, face_tab=None,
             routed=False, sort_by=None, *, used):
    """Console warning texts for one generation (section 52 step D), in a fixed order. `reading`: this
    generation's Reading, or None when the "Forge Couple integration" setting is off (-> []). Couple not
    installed / disabled / Tile mode / arguments not readable -> [].
    - Advanced / Mask mode: WARN_MODE (nothing else).
    - Basic mode, only when regions are used: `used` (required keyword; True when a final line structure
      of the generation has kind "regions", engine.expand_lines; lines may come from inside blocks, design
      notes 54.6; the old template-separator fallback was removed in step 3d):
      WARN_VERTICAL when the direction is vertical, `ad_text` (ADetailer integration and "Add ADetailer
      text" on) and `face_tab` is not False (True = an enabled ADetailer tab with a face / person model,
      None = not known);
      WARN_SORT when `routed` (step C plans stored) and `sort_by` (ADetailer's ad_bbox_sortby value; None =
      not readable -> no warning) is not "Position (left to right)";
      WARN_BATCH when batch_differs(expanded, batch_size);
      WARN_COMMON when common_spans_separator() for the expanded prompts (what Couple parses; the
      templates when `expanded` is empty).
    Never raises."""
    try:
        if reading is None:
            return []
        if reading.settings is None:
            if reading.mode in MODES and reading.mode != BASIC:
                return [WARN_MODE.format(mode=reading.mode)]
            return []
        settings = reading.settings
        if not used:
            return []
        result = []
        if settings.get("direction") == DIRECTIONS["Vertical"] and ad_text and face_tab is not False:
            result.append(WARN_VERTICAL)
        if routed and sort_by is not None and sort_by != AD_SORT_LEFT_TO_RIGHT:
            result.append(WARN_SORT.format(value=_ascii(sort_by)))
        if batch_differs(expanded, batch_size):
            result.append(WARN_BATCH)
        if common_spans_separator(settings, list(expanded or ()) or list(templates or ())):
            result.append(WARN_COMMON.format(syntax=settings["common_parser"]))
        return result
    except Exception:
        return []


def infotext(settings):
    """Value of the "PromptBlocks regions" infotext key, e.g. "basic horizontal, background first"."""
    bg = settings.get("background")
    return f'{settings.get("mode", "basic")} {settings.get("direction", "horizontal")}, background {bg or "none"}'
