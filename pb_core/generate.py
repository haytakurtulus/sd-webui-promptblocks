"""The work of Script.process() at Generate (CLAUDE.md "Architecture", design notes 15, 31a, 33).

Pure Python, no WebUI / gradio imports: scripts/promptblocks.py passes the WebUI parts in (the block
loader, the ADetailer hook installer, console output), so this module is tested with fake `p` objects.

Re-run guard (design notes 33 A): ADetailer calls `p.scripts.process(copy(p))` once more at the last batch
index, on prompts this module already expanded. A `p` that carries our marker (copy() keeps attributes)
and whose prompt lists are still exactly the ones we produced is left alone: no expansion, no change to
state.last_picks / state.last_generated, infotext or the ADetailer table. A new Generate has a new `p`
(no marker). A script that runs process_images() again on the SAME `p` (Loopback, SD upscale,
Outpainting) gets fresh template prompts from p.setup_prompts(), which differ from the marker, so it is
expanded normally. The marker is also set when no blocks are loaded, blocks.json cannot be read
(storage.BlocksFileError, section 49 A) or a BlockCycleError left the prompts unchanged (design
notes 35: the copy shares extra_generation_params, and its re-run must not remove the
"PromptBlocks ADetailer LoRA sync" key the hook wrote).

Per-image infotext (design notes 34): Forge's create_infotext() is called with an index INSIDE the batch
(PNG text of every image, `all_prompts` = the batch slice) and elsewhere with the job-wide index (`all_prompts`
= the full list), so a plain list value would show batch 1's entries on later batches. Per-image keys are
therefore ImageInfotext callables that map the index first (image_index()). The stored seed is per image too
(design notes 42): image i is expanded with base + i, so base + i is what reproduces it.

Randomness engine v2 (design notes 54, steps 3b / 3c): the positive prompts (main and hires: the same
picks.expand_one call per image, so hires picks match) use the keyed engine through pb_core/expansion.py,
with Forge Couple Basic on as final lines (engine.expand_lines: lines from the template or from inside
blocks, 54.6), the negative prompts their own scope (expansion.expand_negative), the ADetailer texts their
own scope per block and tab. "PromptBlocks rng: 2" is written whenever the seed is (clean break: older
images' Block seed does not reproduce their picks).
"""
from . import ad_regions, adetailer, bans, couple, expansion, parser, picks, seeds, state, storage

SEED_INFOTEXT_KEY = "PromptBlocks seed"
RNG_INFOTEXT_KEY = "PromptBlocks rng"
RNG_VERSION = "2"
PICKS_INFOTEXT_KEY = "PromptBlocks picks"
TEMPLATE_INFOTEXT_KEY = "PromptBlocks template"
REGIONS_INFOTEXT_KEY = "PromptBlocks regions"
ADETAILER_INFOTEXT_KEY = adetailer.INFOTEXT_KEY
LORA_SYNC_INFOTEXT_KEY = adetailer.LORA_SYNC_INFOTEXT_KEY

DONE_ATTR = "_promptblocks_done"  # on `p`: the prompt lists as process() left them
_PROMPT_LISTS = ("all_prompts", "all_negative_prompts", "all_hr_prompts", "all_hr_negative_prompts")


def _noop(*_args):
    pass


def image_index(p, index, all_prompts, use_main_prompt=False):
    """Job-wide image index for a create_infotext() call (design notes 34 A): `index` as is when
    `all_prompts` is the full list (Processed.infotext, before-highres save, ADetailer's own save), else
    p.iteration * p.batch_size + index (the PNG text of each image: `all_prompts` = p.prompts, the batch
    slice). Batch count 1: both are the same. Grid infotext (use_main_prompt, design notes 42 B): Forge passes
    index 0 with the LAST batch slice but means the job's first image, so `index` as is. None when anything is missing, broken or out of range."""
    try:
        if isinstance(index, bool) or not isinstance(index, int):
            return None
        total = len(p.all_prompts)
        if use_main_prompt or len(all_prompts) == total:
            g = index
        else:
            it, bs = p.iteration, p.batch_size
            if any(isinstance(x, bool) or not isinstance(x, int) for x in (it, bs)):
                return None
            g = it * bs + index
        return g if 0 <= g < total else None
    except Exception:
        return None


class ImageInfotext:
    """Per-image value of an extra_generation_params key, as a callable for Forge's create_infotext()
    (called with **locals(): p, index, all_prompts, ...). `values` is a plain list (job-wide index ->
    value) or a dict (job-wide index -> raw entry, filled later, e.g. by the ADetailer hook); `fmt`
    turns a raw entry into the text. None / "" / False / missing / any error -> None (key omitted for that image); 0 is
    a value; never raises. Not a list subclass on purpose (Forge checks isinstance(value, list) first).
    Processed.js() serialises a callable as null, so the API does not break."""

    def __init__(self, values, fmt=None):
        self.values = values
        self.fmt = fmt

    def value_at(self, g):
        try:
            if g is None:
                return None
            if isinstance(self.values, dict):
                v = self.values.get(g)
            elif 0 <= g < len(self.values):
                v = self.values[g]
            else:
                return None
            if self.fmt is not None and v is not None:
                v = self.fmt(v)
            return None if v is None or v is False or v == "" else v
        except Exception:
            return None

    def __call__(self, p=None, index=None, all_prompts=None, use_main_prompt=False, **_kwargs):
        try:
            return self.value_at(image_index(p, index, all_prompts, use_main_prompt))
        except Exception:
            return None

    def __eq__(self, other):
        return isinstance(other, ImageInfotext) and (self.values, self.fmt) == (other.values, other.fmt)

    __hash__ = None

    def __repr__(self):
        return f"ImageInfotext({self.values!r})"


def prompt_lists(p):
    """The four prompt lists of `p` as tuples (None for a missing / non-list attribute), compared by
    value: ADetailer's preserve_prompts() puts equal COPIES of the lists back on `p`."""
    result = []
    for attr in _PROMPT_LISTS:
        v = getattr(p, attr, None)
        result.append(tuple(v) if isinstance(v, (list, tuple)) else None)
    return tuple(result)


def already_processed(p):
    """True when `p` (or the object it was copied from) went through process() and its prompt lists are
    still the ones process() left: a second call must do nothing (design notes 33 A)."""
    marker = getattr(p, DONE_ATTR, None)
    return marker is not None and marker == prompt_lists(p)


def mark_processed(p):
    setattr(p, DONE_ATTR, prompt_lists(p))


def expand_list(prompts, rng_seeds, blocks, lora=True, ban_events=None, marker=None):
    """Expanded copies of `prompts` (image i with Block seed rng_seeds[i]). lora=False: NEGATIVE prompts
    (design notes section 13: no block LoRA; section 54: scope neg/main, expansion.expand_negative);
    lora=True: positive prompts (picks.expand_one, the same call as the recorded positive list).
    Each prompt has its own ban set (section 38). `ban_events`: if a list, one events list per prompt.
    `marker`: the region marker setting (54.7; written as a new line in block texts, 54.9 4.3)."""
    result = []
    for pr, sd in zip(prompts, rng_seeds):
        if lora:
            r = picks.expand_one(pr, blocks, sd, marker=marker)
            text, ev = r.text, r.ban_events
        else:
            text, ev = expansion.expand_negative(pr, blocks, sd, marker=marker)
        result.append(text)
        if ban_events is not None:
            ban_events.append(ev)
    return result


def ban_console_lines(pos_events, neg_events):
    """Debug console lines (section 38): one per image whose positive or negative prompt had a ban effect,
    e.g. "bans image 0: ninja: ~happy kept out of %PEmotion | negative: ...". ASCII only."""
    lines = []
    for i in range(max(len(pos_events), len(neg_events))):
        pos = bans.console_line(pos_events[i]) if i < len(pos_events) else ""
        neg = bans.console_line(neg_events[i]) if i < len(neg_events) else ""
        if not pos and not neg:
            continue
        parts = ([pos] if pos else []) + (["negative: " + neg] if neg else [])
        line = f"bans image {i}: " + " | ".join(parts)
        lines.append(line.encode("ascii", "backslashreplace").decode("ascii"))
    return lines


def store_adetailer_additions(p, enabled, blocks, img_uses, img_seeds, hook_ready, log=print, debug=_noop,
                              img_occupied=None, marker=None):
    """Section 31a: hook ADetailer (hook_ready() installs it and says whether an instance is hooked) and
    store the additions per image and tab on p. Nothing is stored when the checkbox is off or no ADetailer
    instance could be hooked. Returns the stored table (None = nothing). Never raises: generation must not
    break because of this. `img_occupied`: per image the positive prompt's occupied map (section 54: the
    ADetailer texts inherit it), None = none. `marker`: the region marker setting."""
    try:
        setattr(p, adetailer.P_ATTR, None)
        setattr(p, adetailer.APPLIED_ATTR, None)
        if not enabled or not hook_ready():
            return None
        errors = []
        table = adetailer.all_additions(blocks, img_uses, img_seeds, errors, occupied=img_occupied, marker=marker)
        if errors:
            log("[PromptBlocks] ADetailer text skipped: " + errors[0]
                + (f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""))
        setattr(p, adetailer.P_ATTR, table)
        # Design notes 34 B: the hook records here what it really appended (job-wide image index ->
        # per tab [(name, text)]); the infotext key reads only these records.
        setattr(p, adetailer.APPLIED_ATTR, {} if table else None)
        debug("adetailer      =", table)
        return table
    except Exception as e:
        log(f"[PromptBlocks] ADetailer text not added: {type(e).__name__}: {e}")
        return None


def store_region_plans(p, enabled, blocks, structures, expanded, img_seeds, keep_loras, hook_ready, log=print,
                       debug=_noop, marker=None):
    """Section 52 step C: when `enabled` (Couple Basic Horizontal, ADetailer integration and "Add ADetailer
    text" on), build the per-image ADetailer routing plans from the images' final line structures
    (ad_regions.build_plans; only images whose structure has kind "regions", design notes 54.11 step 3c)
    and, if any image has one and hook_ready() hooked an ADetailer instance, store them on `p`
    (adetailer.REGIONS_ATTR). Without a plan nothing is set on `p`. Returns the stored plans ({} = none).
    Never raises."""
    try:
        if not enabled:
            return {}
        errors = []
        plans = ad_regions.build_plans(blocks, structures, expanded, img_seeds, keep_loras=keep_loras,
                                       errors=errors, marker=marker)
        if not plans or not hook_ready():
            return {}
        if errors:  # the same texts as store_adetailer_additions(), which already printed the console line
            debug("adetailer regions: skipped texts =", errors)
        setattr(p, adetailer.REGIONS_ATTR, plans)
        if ad_regions.has_additions(plans) and getattr(p, adetailer.APPLIED_ATTR, None) is None:
            setattr(p, adetailer.APPLIED_ATTR, {})
        debug("adetailer regions =", plans)
        return plans
    except Exception as e:
        log(f"[PromptBlocks] ADetailer region routing off: {type(e).__name__}: {e}")
        return {}


def _lora_sync_value(changed):
    return adetailer.LORA_SYNC_VALUE if changed else None


def setup_lora_sync(p, enabled, hook_ready, log=print, debug=_noop):
    """Design notes 35: when "Keep main LoRAs in ADetailer" is on and hook_ready() hooked an ADetailer
    instance, put a fresh adetailer.LoraSync on `p` (its infotext value is an ImageInfotext over the
    per-image change record; the hook adds the key on the first change). Independent of blocks and of
    the section 31a additions. Returns the LoraSync or None. Never raises."""
    try:
        setattr(p, adetailer.LORA_SYNC_ATTR, None)
        if not enabled or not hook_ready():
            return None
        sync = adetailer.LoraSync()
        sync.infotext = ImageInfotext(sync.changed, _lora_sync_value)
        setattr(p, adetailer.LORA_SYNC_ATTR, sync)
        debug("adetailer lora = sync on")
        return sync
    except Exception as e:
        log(f"[PromptBlocks] ADetailer LoRA sync not set up: {type(e).__name__}: {e}")
        return None


def _once(fn):
    # hook_ready() is needed by the LoRA sync and the additions; install it only once per process().
    done = []

    def wrapper():
        if not done:
            done.append(fn())
        return done[0]
    return wrapper


def couple_reading(p, enabled, log=print, debug=_noop):
    """Section 52 step B: Forge Couple's couple.Reading for this generation (its `settings` = the region
    settings in couple.parse_args shape, or None), or None when the setting is off. No console line when
    Couple is not installed; a problem with Couple's arguments gives one console line (process() runs once
    per generation), normal states (Couple disabled, not Basic, Tile mode) go to the debug output only.
    Never raises."""
    if not enabled:
        return None
    try:
        reading = couple.read(p)
    except Exception as e:  # couple.read() never raises; belt and braces
        reading = couple.Reading(None, f"Forge Couple not readable ({type(e).__name__}: {e})", True)
    if reading.reason:
        if reading.warn:
            log(f"[PromptBlocks] Forge Couple integration off for this generation: {reading.reason}")
        else:
            debug("forge couple   =", reading.reason)
    if reading.settings is not None:
        debug("forge couple   =", reading.settings)
    return reading


def warn_once(lines, log=print, debug=_noop):
    """Section 52 step D: print each warning text with the "[PromptBlocks] " prefix, but each distinct text
    at most once per Forge session (state.warned); the debug output gets every one, every time."""
    for line in lines:
        debug("warning        =", line)
        if line in state.warned:
            continue
        state.warned.add(line)
        log("[PromptBlocks] " + line)


def has_regions(structures):
    """True when any of the engine.expand_lines structures has Couple regions (kind "regions")."""
    return any(isinstance(st, dict) and st.get("kind") == ad_regions.REGIONS for st in structures or ())


def couple_warnings(p, reading, templates, expanded, ad_text, routed, sort_by, used=None):
    """couple.warnings() for this generation; reads p.batch_size and (only for Basic Vertical with
    `ad_text`) ADetailer's face / person tabs from `p`. `used`: whether the generation has Couple regions
    (has_regions of the final structures). Never raises."""
    try:
        if reading is None:
            return []
        settings = reading.settings or {}
        face_tab = None
        if ad_text and settings.get("direction") == couple.DIRECTIONS["Vertical"]:
            face_tab = adetailer.face_tab_enabled(p)
        return couple.warnings(reading, templates, expanded, getattr(p, "batch_size", None), ad_text=ad_text,
                               face_tab=face_tab, routed=routed, sort_by=sort_by, used=used)
    except Exception:
        return []


def process(p, tab, args, load_blocks, hook_ready, log=print, debug=_noop, adetailer_enabled=True,
            couple_enabled=False, adetailer_sort=None, region_marker=None):
    """Expand all prompt lists of `p` (see CLAUDE.md "Architecture"). `args` = the Script args
    (block seed, add ADetailer text). `load_blocks()` returns the blocks dict; `hook_ready()` installs
    the ADetailer hook and returns whether it is active.
    Section 52 step B (Settings -> PromptBlocks): `adetailer_enabled` False = no ADetailer additions, no
    LoRA sync and hook_ready() is never called (the accordion checkboxes count as off).
    `couple_enabled` True = read Forge Couple's settings from `p`; in Basic mode every positive prompt
    and hires positive prompt (always, even when Couple's Compatibility switches Couple off for the hires
    pass, so hires picks match the main pass) is expanded as Couple lines (picks.expand_one with the
    regions dict -> engine.expand_lines; lines from the template or from inside blocks, design notes
    54.6), with the same per-image seeds; otherwise one scope (expansion.expand_positive).
    `region_marker`: Settings -> PromptBlocks "Region marker in blocks" (design notes 54.7 / 54.10; None /
    blank = unset: block new lines are Couple breaks); passed to every expansion: positive (Couple off: the
    marker word is written as a new line), negative and ADetailer texts (always written as a new line in
    block texts, 54.9 4.3: it never reaches the model as literal text).
    Section 52 step D: with `couple_enabled` and Couple enabled for this generation, couple.warnings()
    lines go to the console, each distinct text once per session (warn_once). `adetailer_sort` = ADetailer's
    "Sort bounding boxes by" value (shared.opts "ad_bbox_sortby", read by the caller; None = unknown).
    Section 52 step C: with Couple Basic Horizontal and the ADetailer integration on, the images whose
    final structure has regions (kind "regions") get an ad_regions.ImagePlan on `p` (store_region_plans): the
    hook routes each region's ADetailer text to its own [SEP] part and builds automatic per-face prompts
    for an empty ADetailer prompt. Only with "Add ADetailer text" on, and only for ADetailer tabs with a
    face / person model (adetailer.routed_model); other tabs get today's assign() with the additions of the
    whole prompt (design notes 54.11 R2: every use, forced = first use per category in text order, occupied =
    the union of every line's survivors, scope ad/all/...)."""
    if already_processed(p):
        debug("process        = skipped (prompts already expanded by PromptBlocks)")
        return
    state.last_picks[tab] = []
    # Design notes 34 C: a run on the same p (Loopback, SD upscale) starts without the previous run's
    # values; each key below is written again only when this run produces it.
    for key in (ADETAILER_INFOTEXT_KEY, PICKS_INFOTEXT_KEY, TEMPLATE_INFOTEXT_KEY, SEED_INFOTEXT_KEY,
                RNG_INFOTEXT_KEY, LORA_SYNC_INFOTEXT_KEY, REGIONS_INFOTEXT_KEY):
        p.extra_generation_params.pop(key, None)
    for attr in (adetailer.P_ATTR, adetailer.APPLIED_ATTR, adetailer.LORA_SYNC_ATTR, adetailer.REGIONS_ATTR):
        if getattr(p, attr, None) is not None:
            setattr(p, attr, None)

    block_seed = args[0] if args else -1
    add_adetailer = bool(args[1]) if len(args) > 1 else True
    keep_loras = bool(args[2]) if len(args) > 2 else True
    if not adetailer_enabled:
        # Section 52 step B: ADetailer integration off in Settings -> nothing added, no hook installed.
        add_adetailer = keep_loras = False
    hook_ready = _once(hook_ready)
    # Design notes 35: the LoRA sync is a general guard, set up before (and independent of) the blocks.
    setup_lora_sync(p, keep_loras, hook_ready, log, debug)

    try:
        blocks = load_blocks()
    except storage.BlocksFileError as e:
        # Section 49 A (G1 = a): like a BlockCycleError, the prompts stay as written and generation goes on;
        # one ASCII console line says why (the message names the file, line / column and the way back).
        state.last_generated[tab] = False
        log(f"[PromptBlocks] ERROR: {e} Prompts left unchanged (blocks not expanded).")
        mark_processed(p)  # see the "not blocks" case below
        return
    # A Generate with blocks loaded counts even if it picks nothing random (design notes 23b).
    state.last_generated[tab] = bool(blocks)
    if not blocks:
        # Marked too: ADetailer's re-run on copy(p) shares extra_generation_params and must not remove
        # the LoRA sync key (section 33 A guard).
        mark_processed(p)
        return

    base_seed, img_seeds = seeds.block_seeds(block_seed, len(p.all_prompts))
    debug("block seed     =", block_seed, "-> base", base_seed)

    reading = couple_reading(p, couple_enabled, log, debug)
    region_settings = reading.settings if reading is not None else None
    regions = picks.regions_of(region_settings)
    # The hires prompts always use the main pass's regions, whatever Couple's Compatibility toggle says
    # (CLAUDE.md: hires-fix passes pick the same blocks; same per-image seeds -> same picks).
    hr_regions = regions

    original = p.prompt
    original_pos = list(p.all_prompts)
    marker = region_marker if isinstance(region_marker, str) and region_marker.strip() else None
    if marker is not None:
        debug("region marker  =", marker)
    try:
        # Positive list also records the depth-0 picks and the sub-block trace per image (section 15)
        # and the block uses per image (section 31a, ADetailer texts).
        # Section 38: bans apply in every list (each prompt its own ban set); the effects of the main
        # positive / negative lists go to the debug console only (no infotext key).
        img_uses, img_occupied, img_structures, pos_bans, neg_bans = [], [], [], [], []
        new_pos, img_picks, img_traces = picks.expand_recorded(p.all_prompts, img_seeds, blocks,
                                                               uses=img_uses, ban_events=pos_bans,
                                                               regions=regions, occupied=img_occupied,
                                                               structures=img_structures, marker=marker)
        new_neg = expand_list(p.all_negative_prompts, img_seeds, blocks, lora=False, ban_events=neg_bans,
                              marker=marker)
        hr_pos = getattr(p, "all_hr_prompts", None)
        hr_neg = getattr(p, "all_hr_negative_prompts", None)
        # Hires positive: the same picks.expand_one call as the main positive list (same scope, same seed).
        new_hr_pos = (picks.expand_recorded(hr_pos, img_seeds, blocks, regions=hr_regions, marker=marker)[0]
                      if hr_pos else None)
        new_hr_neg = expand_list(hr_neg, img_seeds, blocks, lora=False, marker=marker) if hr_neg else None
    except parser.BlockCycleError as e:
        log(f"[PromptBlocks] ERROR: {e} - prompts left unchanged")
        mark_processed(p)  # see the "not blocks" case above
        return

    for line in ban_console_lines(pos_bans, neg_bans):
        debug(line)

    table = store_adetailer_additions(p, add_adetailer, blocks, img_uses, img_seeds, hook_ready, log, debug,
                                      img_occupied=img_occupied, marker=marker)
    # Section 52 step C: with Couple regions (Horizontal) each region's ADetailer text goes to its own [SEP]
    # part, and an empty ADetailer prompt becomes one automatic part per region.
    # Only with "Add ADetailer text" on (add_adetailer is already False when the integration is off).
    route = (add_adetailer and regions is not None
             and region_settings.get("direction") == couple.DIRECTIONS["Horizontal"])
    plans = store_region_plans(p, route, blocks, img_structures, new_pos, img_seeds, keep_loras, hook_ready,
                               log, debug, marker=marker)
    used = has_regions(img_structures)
    # Section 52 step D: Couple / ADetailer combinations that do not work as the user may expect.
    warn_once(couple_warnings(p, reading, original_pos, new_pos, add_adetailer, bool(plans), adetailer_sort,
                              used=used), log, debug)
    # Sections 33 F / 34 B: what the hook really appended to ADetailer's prompts, per image (information
    # only, not pasted). Images the hook did not touch (ADetailer Enable off, tab off) get no key.
    applied = getattr(p, adetailer.APPLIED_ATTR, None)
    if (table or ad_regions.has_additions(plans)) and isinstance(applied, dict):
        p.extra_generation_params[ADETAILER_INFOTEXT_KEY] = ImageInfotext(applied, adetailer.infotext_summary)

    state.last_picks[tab] = img_picks[0] if img_picks else []
    summaries = [picks.summary(pk, tr) for pk, tr in zip(img_picks, img_traces)]
    if any(summaries):
        # One summary per image (job-wide index, design notes 34 A); None -> key omitted for that image.
        p.extra_generation_params[PICKS_INFOTEXT_KEY] = ImageInfotext([s or None for s in summaries])

    changed = new_pos != p.all_prompts or new_neg != p.all_negative_prompts

    p.all_prompts = new_pos
    p.all_negative_prompts = new_neg
    if new_hr_pos is not None:
        p.all_hr_prompts = new_hr_pos
    if new_hr_neg is not None:
        p.all_hr_negative_prompts = new_hr_neg
    mark_processed(p)

    if changed:
        p.extra_generation_params[TEMPLATE_INFOTEXT_KEY] = original
        # Design notes 42 A: the seed image i was expanded with (strings: seed 0 must be written).
        p.extra_generation_params[SEED_INFOTEXT_KEY] = ImageInfotext([str(s) for s in img_seeds])
        # Design notes 54.3 / 54.11: which randomness engine made the picks (information only, not pasted).
        p.extra_generation_params[RNG_INFOTEXT_KEY] = RNG_VERSION
        # Section 52 step B / 54.11 step 3c: only when a positive prompt's final structure has Couple
        # regions (lines from the template or from inside blocks).
        if used:
            p.extra_generation_params[REGIONS_INFOTEXT_KEY] = couple.infotext(region_settings)

    debug("changed        =", changed)
    debug("all_prompts    =", p.all_prompts)
    debug("all_hr_prompts =", getattr(p, "all_hr_prompts", None))
    debug("all_negative_prompts =", p.all_negative_prompts)
