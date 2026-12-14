"""Body of POST /promptblocks/preview (pure: no gradio, no WebUI), incl. Forge Couple regions (section 53).

scripts/promptblocks.py only registers the route and passes the settings in; the browser devtools servers
can use the same function.

Without a "couple" payload the body is exactly the one the route built before section 53 (one expansion
of the whole prompt), except that with "Add ADetailer text" or the ADetailer integration off (section 54
P6, in every path, as at Generate) no ADetailer additions are computed: "adetailer" has no tabs and no
errors, and there are no ADetailer ban lines or ADetailer-only unknown / all_inactive names. With a payload (the accordion JS read Forge Couple's widgets of the same tab):
- "Forge Couple integration" setting off -> the same body, plus "notes" when Couple's Enable is on
  (NOTE_INTEGRATION_OFF) and when its separator box holds the "/n" typo (NOTE_SEPARATOR).
- setting on -> Couple's values go through couple.parse_args() (the generation's validation: Basic mode
  only, Tile mode / Advanced / Mask -> no regions). When the prompt really splits into regions
  (couple.regions_used), it is expanded with regions.expand_regions() like at Generate and the body gets
  "regions" ([{"label", "text"}], the expanded pieces as Forge Couple splits them: the common line is
  "Background", the others "Region 1..n" in text order), "region_slots" ([{"label", "slots"}], the slots
  occupied per region, only regions that have some; present whenever "regions" is, possibly []; the
  prompt-wide "occupied_slots" stays, the JS shows "region_slots" instead) and, for Basic Horizontal with
  the ADetailer
  integration and "Add ADetailer text" on, "ad_parts" ([{"label": "ADetailer face k", "text"}], what
  ADetailer's 1st tab gets per face, from ad_regions.image_plan() / ImagePlan.route() as the hook does;
  the 1st tab's "every face" entry of "adetailer" is then dropped).
  couple.warnings() texts (Vertical, sort order, Advanced / Mask, separator inside a block) go to "notes".
Keys are added only when they have content, so a payload that changes nothing gives today's body.

Section 54 step 3b: the prompt is expanded with picks.expand_one, the SAME call Generate makes for image
0's positive prompt (engine v2 unless picks.uses_old_regions: the Couple-regions path, still the old
engine until step 3c), and the ADetailer additions with the same arguments as at Generate (forced first
uses, the occupied map), so the same seed gives the same text and records. "occupied_slots" on the v2
path is the survivors' occupied map (every depth, design notes 54.11 R7).
"""
import random
import re
import types

from . import ad_regions, adetailer, bans, chance, couple, parser, picks, regions as region_rules, storage, subrows

BACKGROUND_LABEL = "Background"
REGION_LABEL = "Region {n}"
FACE_LABEL = "ADetailer face {n}"
NOTE_INTEGRATION_OFF = ("Forge Couple is on, but PromptBlocks' Couple integration is off"
                        " (Settings -> PromptBlocks)")
SEPARATOR_TYPO = "/n"
# The separator box holds only "/n" typos (with whitespace / "\n" escapes around or between them).
_TYPO_ONLY = re.compile(r"(?:\s|/n|\\n)*")
NOTE_SEPARATOR = ("Couple separator '/n' is literal text; use \\n or leave it empty for new lines")
ADDED_PREFIX = "+ "
NOTHING_ADDED = "(nothing added)"


def _random_seed():
    return random.randrange(2**32)


def couple_args(payload):
    """The accordion JS's "couple" object -> the dict form of couple.parse_args() (None when it is not a
    dict). JS keys: enable, compatibility, mode, separator, direction, background, use_tile (optional;
    img2img Tile tab), common_parser (optional: Couple's Common Prompts "Syntax" radio; missing -> "off").
    Values are passed on unchecked: parse_args validates them."""
    if not isinstance(payload, dict):
        return None
    return {
        "enable": payload.get("enable"),
        "disable_hr": payload.get("compatibility", True),
        "mode": payload.get("mode"),
        "separator": payload.get("separator"),
        "direction": payload.get("direction"),
        "background": payload.get("background"),
        "use_tile": payload.get("use_tile"),
        "common_parser": payload.get("common_parser", couple.COMMON_OFF),
    }


def separator_typo(separator):
    """True when Couple's separator box holds the "/n" typo: after stripping, it is made only of "/n"
    (at least one) plus whitespace / "\\n" escapes ("/n", " /n ", "/n/n", "/n\\n"); "x/next" is not."""
    if not isinstance(separator, str):
        return False
    value = separator.strip()
    return SEPARATOR_TYPO in value and bool(_TYPO_ONLY.fullmatch(value))


def couple_state(payload, enabled):
    """(couple.Reading or None, notes) for the preview. None when there is no readable payload or the
    integration setting is off; notes: NOTE_INTEGRATION_OFF (Couple on, setting off) and NOTE_SEPARATOR
    (Couple on, separator box holds the "/n" typo: separator_typo)."""
    args = couple_args(payload)
    if args is None:
        return None, []
    on = args["enable"] is True or (type(args["enable"]) is int and args["enable"] != 0)
    notes = []
    if on and not enabled:
        notes.append(NOTE_INTEGRATION_OFF)
    if on and separator_typo(args["separator"]):
        notes.append(NOTE_SEPARATOR)
    if not enabled:
        return None, notes
    return couple.parse_args(args), notes


def ad_state(payload):
    """The accordion JS's "adetailer" object (ADetailer's global Enable and its 1st tab) -> {"enable",
    "tab_enable", "model", "prompt"}, or None when it is missing or not readable."""
    if not isinstance(payload, dict):
        return None
    enable, tab_enable = payload.get("enable"), payload.get("tab_enable")
    model, prompt = payload.get("model"), payload.get("prompt")
    if not all(isinstance(x, bool) for x in (enable, tab_enable)):
        return None
    if not isinstance(model, str) or not isinstance(prompt, str):
        return None
    return {"enable": enable, "tab_enable": tab_enable, "model": model, "prompt": prompt}


def _routed(ad):
    return adetailer.routed_model(types.SimpleNamespace(ad_model=ad["model"]))


def face_tab(ad):
    """couple.warnings()'s face_tab from the 1st tab only: False = ADetailer off, True = 1st tab on with a
    face / person model, None = not known (no payload, or the other tabs may have one)."""
    if ad is None:
        return None
    if not ad["enable"]:
        return False
    if ad["tab_enable"] and _routed(ad):
        return True
    return None


def ad_prompt_parts(ad_prompt, main):
    """ADetailer's own _get_prompt (scripts/!adetailer.py line 289): the prompt split on [SEP], an empty
    part -> the image's main prompt, "[PROMPT]" inside a part -> the main prompt."""
    parts = ad_regions.split_parts(ad_prompt)
    return [main if not p else p.replace("[PROMPT]", main) if "[PROMPT]" in p else p for p in parts]


def face_parts(plan, ad, main, keep_loras):
    """[text per face] for ADetailer's 1st tab, or None (no line to show).
    `ad` None (ADetailer's widgets not readable): what the plan adds per region ("+ text" /
    NOTHING_ADDED), no automatic prompt. ADetailer off, 1st tab off or its model not a face / person model
    (adetailer.routed_model) -> None. Otherwise the parts the hook would hand to ADetailer: plan.route()
    on the 1st tab's prompt, then (keep_loras) the main prompt's LoRA tags (adetailer.sync_loras)."""
    if ad is None:
        result = []
        for items in plan.tab_additions(0):
            texts = [t for _, t in items]
            result.append(ADDED_PREFIX + adetailer.JOINER.join(texts) if texts else NOTHING_ADDED)
        return result
    if not ad["enable"] or not ad["tab_enable"] or not _routed(ad):
        return None
    parts, _ = plan.route(0, ad["prompt"], ad_prompt_parts(ad["prompt"], main))
    if keep_loras:
        parts = adetailer.sync_loras(parts, main)
    return list(parts)


def region_lines(text, separator, background):
    """[{"label", "text"}] of the expanded `text` split the way Forge Couple splits it."""
    pieces = text.split(separator)
    common = region_rules.common_index(len(pieces), background)
    result, k = [], 0
    for i, piece in enumerate(pieces):
        if i == common:
            label = BACKGROUND_LABEL
        else:
            k += 1
            label = REGION_LABEL.format(n=k)
        result.append({"label": label, "text": piece})
    return result


def region_slots(prompt, blocks, separator, background, chance_events):
    """[{"label", "slots"}] of the template `prompt`'s lines (labels as region_lines), each with the sorted
    slots occupied in that region the way regions.expand_regions counts them: the line's explicit calls
    (parser.occupied_slots) plus the slots its won %Category?NN picks take, and for every non-common line
    also the common line's. Lines without an occupied slot are left out."""
    lines = prompt.split(separator)
    common = region_rules.common_index(len(lines), background)
    others = [i for i in range(len(lines)) if i != common]
    region = {i: k for k, i in enumerate(others)}  # line index -> region index ("region" key of the events)
    events = {}
    for e in chance_events or []:
        events.setdefault(e.get(region_rules.REGION_KEY), []).append(e)
    common_slots = set()
    if common is not None:
        common_slots = set(chance.occupied_slots(parser.occupied_slots(lines[common], blocks), events.get(None)))
    result = []
    for entry, (i, line) in zip(region_lines(prompt, separator, background), enumerate(lines)):
        if i == common:
            slots = common_slots
        else:
            own = chance.occupied_slots(parser.occupied_slots(line, blocks), events.get(region[i]))
            slots = set(own) | common_slots
        if slots:
            result.append({"label": entry["label"], "slots": sorted(slots)})
    return result


def occupied_slot_list(result, prompt, blocks):
    """Sorted slot names for "occupied_slots" of an expand_one() result: the survivors' occupied map on the
    v2 path (design notes 54.11 R7: nested occupiers count too); on the old Couple-regions path (no map)
    the explicit calls of `prompt` plus the slots its won %Category?NN picks take, as before."""
    if result.occupied is None:
        return chance.occupied_slots(parser.occupied_slots(prompt, blocks), result.chance_events)
    return sorted(slot for slot, who in result.occupied.items() if who)


def preview_response(prompt, seed=None, *, load=None, couple_payload=None, ad_payload=None,
                     add_adetailer=None, keep_loras=None, couple_enabled=False, adetailer_enabled=True,
                     ad_sort=None, new_seed=_random_seed):
    """Whole body of POST /promptblocks/preview (module docstring). `seed` None / < 0 -> new_seed().
    `load()` returns the blocks (default storage.load_blocks; an unreadable blocks.json -> {"error"}).
    `add_adetailer` / `keep_loras`: the accordion's two checkboxes (None = not sent = on); with the
    ADetailer integration setting off both count as off (as at Generate). `ad_sort`: ADetailer's "Sort
    bounding boxes by" value (None = not known)."""
    from_field = seed is not None and seed >= 0
    seed = seed if from_field else new_seed()
    try:
        blocks = (load or storage.load_blocks)()
    except storage.BlocksFileError as e:  # section 49 A: shown in the preview box
        return {"error": str(e)}

    reading, notes = couple_state(couple_payload, couple_enabled)
    settings = reading.settings if reading is not None else None
    regions = picks.regions_of(settings)
    # The same condition as at Generate (picks.expand_recorded), so both pick the same path.
    use_regions = picks.uses_old_regions(prompt, regions)

    try:
        result = picks.expand_one(prompt, blocks, seed, regions)
    except parser.BlockCycleError as e:
        return {"error": str(e)}
    text, trace, uses = result.text, result.trace, result.uses
    ban_events, chance_events = result.ban_events, result.chance_events
    unknown, all_inactive = parser.preview_warnings(text, blocks)
    # As at Generate (generate.process): "Add ADetailer text" or the ADetailer integration off -> nothing
    # is added, so no ADetailer tabs, errors, ban lines or warnings (section 54 P6: in every path).
    ad_text = adetailer_enabled and add_adetailer is not False
    # Section 31a: ADetailer additions of the first image (its block seed is `seed`).
    # Section 38 step 4: resolved under the image's ban set, like at Generate.
    ad_errors, ad_ban_events, additions = [], [], []
    if ad_text:
        additions = adetailer.image_additions(blocks, uses, seed, ad_errors, ban_events=ad_ban_events,
                                              occupied=result.occupied)
        unknown, all_inactive = adetailer.preview_warnings(additions, blocks, unknown, all_inactive)
    body = {
        "text": text,
        "seed": seed,
        "from_field": from_field,
        "unknown": unknown,
        "all_inactive": all_inactive,
        "subs_picked": subrows.api_trace(trace),
        "occupied_slots": occupied_slot_list(result, prompt, blocks),
        # Section 43: one line per depth-0 %Category?NN token of the example.
        "chance": chance.chance_lines(chance_events),
        "adetailer": {"tabs": adetailer.preview_entries(additions), "errors": ad_errors},
        # Section 38: one line per ban effect ([] when no ban changed anything).
        "bans": bans.ban_lines(ban_events) + adetailer.preview_ban_lines(ad_ban_events),
    }
    if couple_payload is None:
        return body

    # Section 53: Forge Couple regions (only with the integration setting on, see couple_state).
    sync = adetailer_enabled and keep_loras is not False
    ad = ad_state(ad_payload)
    routed = False
    if use_regions:
        body["regions"] = region_lines(text, settings["separator"], settings["background"])
        # Review fix (section 52): slots are per region, the prompt-wide "occupied_slots" would mislead.
        body["region_slots"] = region_slots(prompt, blocks, settings["separator"], settings["background"],
                                            chance_events)
        # "Add ADetailer text" off: the tabs are already empty (no additions were computed above).
        if ad_text and settings.get("direction") == couple.DIRECTIONS["Horizontal"]:
            plan = ad_regions.image_plan(blocks, prompt, text, uses, seed, separator=settings["separator"],
                                         background=settings["background"], keep_loras=sync, errors=[])
            routed = plan is not None
            parts = face_parts(plan, ad, text, sync) if plan is not None else None
            if parts:
                body["ad_parts"] = [{"label": FACE_LABEL.format(n=k + 1), "text": t}
                                    for k, t in enumerate(parts)]
                # The 1st tab's text goes per face now: its "every face" line would mislead.
                body["adetailer"]["tabs"] = [t for t in body["adetailer"]["tabs"] if t.get("tab") != 1]
    if reading is not None:
        notes += couple.warnings(reading, [prompt], [text], None, ad_text=ad_text,
                                 face_tab=face_tab(ad) if ad_text else None, routed=routed, sort_by=ad_sort)
    if notes:
        body["notes"] = notes
    return body
