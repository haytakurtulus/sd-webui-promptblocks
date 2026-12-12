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

Only Basic mode gives regions (section 52 spec v1). Everything else -> None plus a reason.
"""
from collections import namedtuple

from . import regions as region_rules

TITLE = "Forge Couple"
FILENAME = "forge_couple.py"
ARG_COUNT = 17

BASIC = "Basic"
MODES = (BASIC, "Advanced", "Mask")
DIRECTIONS = {"Horizontal": "horizontal", "Vertical": "vertical"}
BACKGROUNDS = {"None": None, "First Line": region_rules.FIRST, "Last Line": region_rules.LAST}

# settings: dict or None. reason: why there are no regions (None when settings is set, or Couple is not
# installed). warn: True when the reason is a problem worth one console line (unreadable / unexpected
# arguments); False for normal states (Couple disabled, not Basic, Tile mode), which go to debug output.
Reading = namedtuple("Reading", "settings reason warn")
NOT_INSTALLED = Reading(None, None, False)


def couple_separator(text):
    """Forge Couple's own separator rule (scripts/forge_couple.py, after_extra_networks_activate)."""
    separator = text.replace("\\n", "\n").replace("\\t", " ")
    if not separator.strip():
        separator = "\n"
    return separator


def _is_flag(value):
    # Gradio checkboxes give bool; an API call may give 0 / 1. Couple itself tests truthiness.
    return isinstance(value, (bool, int))


def parse_args(args):
    """Forge Couple's script args (list / tuple, or a dict with the keys "enable", "disable_hr", "mode",
    "separator", "direction", "background", optional "use_tile") -> Reading.

    Regions only for an enabled Couple in Basic mode outside Tile mode: settings = {"separator": str,
    "background": None | "first" | "last", "direction": "horizontal" | "vertical", "mode": "basic",
    "hires": bool (False when Couple's Compatibility toggle switches it off during the hires pass;
    information only: PromptBlocks uses the regions for the hires prompts either way)}.
    Never raises."""
    try:
        if isinstance(args, dict):
            enable, disable_hr, mode = args["enable"], args["disable_hr"], args["mode"]
            separator, direction, background = args["separator"], args["direction"], args["background"]
            use_tile = args.get("use_tile")
        elif isinstance(args, (list, tuple)):
            if len(args) != ARG_COUNT:
                return Reading(None, f"Forge Couple sent {len(args)} arguments, expected {ARG_COUNT}", True)
            enable, disable_hr, mode, separator, direction, background = args[:6]
            use_tile = args[11]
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
            return Reading(None, f"Forge Couple {mode} mode (PromptBlocks regions: Basic mode only)", False)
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
        }, None, False)
    except Exception as e:
        return Reading(None, f"Forge Couple arguments not readable ({type(e).__name__}: {e})", True)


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


def infotext(settings):
    """Value of the "PromptBlocks regions" infotext key, e.g. "basic horizontal, background first"."""
    bg = settings.get("background")
    return f'{settings.get("mode", "basic")} {settings.get("direction", "horizontal")}, background {bg or "none"}'
