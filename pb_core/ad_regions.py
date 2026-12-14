"""ADetailer [SEP] routing for Forge Couple regions (design notes section 52, step C).

Pure Python, no WebUI imports. Applies only when the image's prompt has Forge Couple region lines (the
final structure of engine.expand_lines, kind "regions", design notes 54.6 / 54.11 step 3c: lines may come
from the template or from inside blocks), Couple's direction is Horizontal and the ADetailer integration
setting is on; generate.process() decides that and stores one ImagePlan per such image on `p`
(adetailer.REGIONS_ATTR, {job-wide image index: ImagePlan}). The ADetailer hook (adetailer.py) only calls
ImagePlan.route(); it does not import this module.

ADetailer facts this relies on (ADetailer 26.2.0, extensions/adetailer/scripts/!adetailer.py; ADetailer-Neo
has the same code in scripts/adetailer.py):
- _get_prompt (line 297): parts = re.split(r"\\s*\\[SEP\\]\\s*", ad_prompt); an empty part becomes the image's
  main prompt p.all_prompts[i] (lines 298-301), "[PROMPT]" inside a part is replaced by it (302-303).
  An empty ad_prompt is therefore one empty part -> the whole main prompt.
- i2i_prompts_replace (lines 627-635): detected face j gets part min(j, len(parts) - 1), so with fewer parts
  than faces the LAST part is reused for every further face.
- _postprocess_image_inner (line 867): a part that is only "[SKIP]" skips that face.

Region k = index among the NON-common lines, left to right (the structure line's "region" value, also the
"region" key on its records; None = the background line). With Horizontal tiles and ADetailer's "Position
(left to right)" sort, part k is the k-th face from the left.
"""
import re

from . import adetailer
from .lora import split_lora_tags, strip_lora_tags

SEP = "[SEP]"
SEP_JOINER = " " + SEP + " "  # how a [SEP]-joined prompt is written (infotext, docs)
_SEP_SPLIT = re.compile(r"\s*\[SEP\]\s*")  # ADetailer's own split (scripts/!adetailer.py line 297)
_SKIP = re.compile(r"^\s*\[SKIP\]\s*$")     # ADetailer's own [SKIP] rule (line 867)

# Subject-count items (section 52 step C, acceptance 4): whole comma-separated items only.
_SUBJECT_COUNT = re.compile(r"\d+\+?(?:girl|boy|other)s?|multiple (?:girls|boys|others)|couple|group",
                            re.IGNORECASE)
_WEIGHT = re.compile(r"^(.*?)\s*:\s*[-+]?(?:\d+\.?\d*|\.\d+)$", re.DOTALL)
_BRACKETS = (("(", ")"), ("[", "]"))


def split_parts(ad_prompt):
    """An ADetailer prompt split into its [SEP] parts with ADetailer's own rule (no empty-part replacement)."""
    return _SEP_SPLIT.split(ad_prompt)


def is_empty_prompt(ad_prompt):
    """True when the user left the ADetailer prompt of a tab empty (blank / whitespace only). Non-string
    (args not readable) -> False: the user's parts are used."""
    return isinstance(ad_prompt, str) and not ad_prompt.strip()


def _bare(item):
    # The item's words without surrounding attention brackets and an attention weight:
    # " ((2girls:1.2)) " -> "2girls". Only matching outer pairs are removed.
    s = item.strip()
    while True:
        for left, right in _BRACKETS:
            if len(s) >= 2 and s.startswith(left) and s.endswith(right):
                s = s[1:-1].strip()
                m = _WEIGHT.match(s)
                if m:
                    s = m.group(1).strip()
                break
        else:
            return s


def is_subject_count(item):
    """True when the comma-separated `item` (trimmed, case-insensitive, without surrounding attention
    brackets / weight) is a subject-count tag: 1girl, 2girls, 6+girls, 1boy, 3others, multiple girls /
    boys / others, couple, group. "solo" and everything else is kept."""
    return bool(_SUBJECT_COUNT.fullmatch(_bare(item)))


def strip_subject_counts(text):
    """`text` without its subject-count items (is_subject_count) and without blank items, the other items
    kept as written, joined with ","; leading / trailing whitespace removed."""
    items = [it for it in text.split(",") if it.strip() and not is_subject_count(it)]
    return ",".join(items).strip()


def face_text(common, region):
    """The automatic per-face prompt base (acceptance 3): the common line's expanded text + ", " + the
    region's expanded text (only the region's when there is no common line), each without LoRA tags (the
    "Keep main LoRAs in ADetailer" sync adds those) and without subject-count items."""
    pieces = []
    for text in (common, region):
        if isinstance(text, str):
            cleaned = strip_subject_counts(strip_lora_tags(text))
            if cleaned:
                pieces.append(cleaned)
    return adetailer.JOINER.join(pieces)


class ImagePlan:
    """One image's routing data. `bases`: the automatic prompt base per region (face_text). `additions`:
    per ADetailer tab (adetailer.TABS) a list with one [(block name, text)] list per region. `main`: the
    image's expanded main prompt (ADetailer's own fallback for an empty prompt). `loras`: LoRA tags
    appended at the end of every automatic part ([] when "Keep main LoRAs in ADetailer" is on: the sync
    adds them)."""

    def __init__(self, bases, additions, main, loras=()):
        self.bases = list(bases)
        self.additions = additions
        self.main = main
        self.loras = list(loras)

    def __repr__(self):
        return f"ImagePlan({self.bases!r}, {self.additions!r})"

    def tab_additions(self, n):
        if isinstance(n, bool) or not isinstance(n, int) or not (0 <= n < len(self.additions)):
            return [[] for _ in self.bases]
        return self.additions[n]

    def _lora_items(self):
        return [("", tag) for tag in self.loras]

    def route(self, n, ad_prompt, parts):
        """(new parts, PartAdditions or None) for ADetailer tab `n`, the user's raw `ad_prompt` of that tab
        and the `parts` ADetailer's get_prompt returned.
        - Empty ad_prompt: one automatic part per region, base + that region's additions (adetailer.assign
          joining) + self.loras; a region whose base is empty falls back to the main prompt (ADetailer's
          own rule for an empty part; it carries the LoRA tags already).
        - Otherwise: with fewer parts than regions the last part is repeated (what ADetailer does for the
          further faces), then part k gets region k's additions ([SKIP] parts none); parts beyond the
          region count stay unchanged. No additions at all -> `parts` itself.
        The record lists what was appended per part (None when nothing was)."""
        adds = self.tab_additions(n)
        if is_empty_prompt(ad_prompt):
            new = [adetailer.assign([base], adds[k] + self._lora_items())[0] if base
                   else adetailer.assign([self.main], adds[k])[0] for k, base in enumerate(self.bases)]
            return new, (adetailer.PartAdditions(list(a) for a in adds) if any(adds) else None)
        if not parts or not any(adds):
            return parts, None
        result = list(parts) + [parts[-1]] * max(0, len(self.bases) - len(parts))
        applied = []
        for k in range(len(self.bases)):
            if _SKIP.match(result[k]) or not adds[k]:
                applied.append([])
                continue
            result[k] = adetailer.assign([result[k]], adds[k])[0]
            applied.append(list(adds[k]))
        return result, (adetailer.PartAdditions(applied) if any(applied) else None)


REGIONS = "regions"
BACKGROUND_ROLE = "bg"


def plan_lines(structure):
    """(background line or None, [region lines in text order]) of an engine.expand_lines structure, or
    None when it has no Couple regions (None / not kind "regions" / no line other than the background)."""
    if not isinstance(structure, dict) or structure.get("kind") != REGIONS:
        return None
    lines = [line for line in structure.get("lines") or () if isinstance(line, dict)]
    bg = next((line for line in lines if line.get("role") == BACKGROUND_ROLE), None)
    others = [line for line in lines if line is not bg]
    if not others:
        return None
    return bg, others


def line_uses(line, bg):
    """The block uses of region line `line` and the background line `bg` (None = none), in text order of
    the final prompt (the background line's first when it comes first)."""
    own = list(line.get("uses") or [])
    if bg is None:
        return own
    common = list(bg.get("uses") or [])
    return common + own if bg.get("index", 0) < line.get("index", 0) else own + common


def image_plan(blocks, structure, expanded, seed, *, with_additions=True, keep_loras=True, errors=None,
               marker=None):
    """ImagePlan of one image from its final line structure (engine.expand_lines, picks.expand_one), or
    None when it has no Couple regions (plan_lines). One part per region line, in text order:
    - base: face_text(background line text, own line text);
    - additions: the block ADetailer texts of the line's and the background line's uses (line_uses),
      each resolved in its own key scope ad/r{k}/{block}/tab{t} with the image's Block seed `seed`
      (expansion.ad_text), forced %Category picks = the line's "forced" (own line first, then the
      background's), occupied slots = the line's "occupied" (own + background), bans = the bans of those
      uses (bans.used_bans, inside adetailer.image_additions).
    `with_additions` False -> no block ADetailer texts (only the automatic prompts). `keep_loras` False
    ("Keep main LoRAs in ADetailer" off) -> the automatic parts get the LoRA tags of `expanded` (in order,
    no duplicates), as ADetailer's own empty-prompt fallback would have them. `errors`: as
    adetailer.image_additions. `marker`: the region marker setting (written as a new line in block texts
    reached from ADetailer texts, expansion.ad_text)."""
    found = plan_lines(structure)
    if found is None or not isinstance(expanded, str):
        return None
    bg, others = found
    bg_text = bg.get("text") if bg is not None else None
    bases = [face_text(bg_text, line.get("text")) for line in others]
    per_region = []
    for k, line in enumerate(others):
        if not with_additions:
            per_region.append([[] for _ in range(adetailer.TABS)])
            continue
        region = line.get("region")
        per_region.append(adetailer.image_additions(
            blocks, line_uses(line, bg), seed, errors, forced=line.get("forced"),
            occupied=line.get("occupied"), region=region if isinstance(region, int) else k, marker=marker))
    additions = [[per_region[k][t] for k in range(len(others))] for t in range(adetailer.TABS)]
    loras = [] if keep_loras else split_lora_tags(expanded)[1]
    return ImagePlan(bases, additions, expanded, loras)


def build_plans(blocks, structures, expanded, seeds, *, with_additions=True, keep_loras=True, errors=None,
                marker=None):
    """{job-wide image index: ImagePlan} for every image that has one (image_plan over the index-aligned
    lists of structures, expanded prompts and Block seeds); {} when none."""
    result = {}
    for i, (structure, exp, seed) in enumerate(zip(structures, expanded, seeds)):
        plan = image_plan(blocks, structure, exp, seed, with_additions=with_additions, keep_loras=keep_loras,
                          errors=errors, marker=marker)
        if plan is not None:
            result[i] = plan
    return result


def has_additions(plans):
    """True when any plan has any block addition (the infotext record is needed)."""
    return any(any(any(region) for region in tab) for plan in plans.values() for tab in plan.additions)
