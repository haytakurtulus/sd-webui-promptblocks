"""ADetailer [SEP] routing for Forge Couple regions (design notes section 52, step C).

Pure Python, no WebUI imports. Applies only when the image's prompt was expanded region by region
(regions.expand_regions, Couple Basic mode), Couple's direction is Horizontal and the ADetailer integration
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

Region k = index among the NON-common lines, left to right (the "region" key regions.expand_regions puts on
block uses; None = the common / background line). With Horizontal tiles and ADetailer's "Position (left to
right)" sort, part k is the k-th face from the left.
"""
import hashlib
import re

from . import adetailer
from . import regions as region_rules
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


def region_uses(uses, k):
    """The block uses of the common region and region k (in their recorded order)."""
    return [u for u in uses or [] if isinstance(u, dict) and u.get(region_rules.REGION_KEY) in (None, k)]


def region_forced(uses, k):
    """{category: block} of the forced %Category picks for region k's ADetailer texts: region k's own
    picks win over the common region's (adetailer.category_picks takes the first pick of a category, so
    region k's uses are listed before the common ones, whatever line the background is)."""
    own = [u for u in uses or [] if isinstance(u, dict) and u.get(region_rules.REGION_KEY) == k]
    common = [u for u in uses or [] if isinstance(u, dict) and u.get(region_rules.REGION_KEY) is None]
    return adetailer.category_picks(own + common)


def region_seed(seed, k):
    """The seed for region k's ADetailer texts (unforced %Category / ~b*slot / Random sub-block draws) in an
    image whose block seed is `seed`. Each region gets its own, so two faces with the same ADetailer text
    do not always draw the same picks. Deterministic across Python sessions (sha256 of "seed:k", first 8
    bytes as an unsigned int, independent of PYTHONHASHSEED); different for every (seed, k), so image i+1's
    seed (base + i + 1) does not repeat image i's region seeds. Only used with regions; region-free
    generation resolves ADetailer texts with the image's own seed."""
    digest = hashlib.sha256(f"{seed}:{k}".encode("ascii")).digest()
    return int.from_bytes(digest[:8], "big")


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


def image_plan(blocks, template, expanded, uses, seed, *, separator, background, with_additions=True,
               keep_loras=True, errors=None):
    """ImagePlan of one image, or None when the template has no region separator (expand_regions then
    did a plain expansion), there is no non-common region, or the expanded prompt does not split into
    the same number of lines as the template (a block text containing the separator; no routing then).
    `uses`: the image's block uses with "region" keys; `seed`: its block seed (region k's ADetailer texts
    use region_seed(seed, k); forced %Category picks: region_forced); `with_additions` False ->
    no block ADetailer texts (only the automatic prompts). `keep_loras` False ("Keep main LoRAs in
    ADetailer" off) -> the automatic parts get the LoRA tags of `expanded` (in order, no duplicates), as
    ADetailer's own empty-prompt fallback would have them. `errors`: as adetailer.image_additions."""
    if not isinstance(template, str) or not isinstance(expanded, str) or separator not in template:
        return None
    n_lines = len(template.split(separator))
    lines = expanded.split(separator)
    if len(lines) != n_lines:
        return None
    common = region_rules.common_index(n_lines, background)
    others = [i for i in range(n_lines) if i != common]
    if not others:
        return None
    common_text = lines[common] if common is not None else None
    bases = [face_text(common_text, lines[i]) for i in others]
    per_region = [adetailer.image_additions(blocks, region_uses(uses, k), region_seed(seed, k), errors,
                                            forced=region_forced(uses, k)) if with_additions
                  else [[] for _ in range(adetailer.TABS)] for k in range(len(others))]
    additions = [[per_region[k][t] for k in range(len(others))] for t in range(adetailer.TABS)]
    loras = [] if keep_loras else split_lora_tags(expanded)[1]
    return ImagePlan(bases, additions, expanded, loras)


def build_plans(blocks, templates, expanded, uses_per_image, seeds, *, separator, background,
                with_additions=True, keep_loras=True, errors=None):
    """{job-wide image index: ImagePlan} for every image that has one (image_plan); {} when none."""
    result = {}
    for i, (tpl, exp, uses, seed) in enumerate(zip(templates, expanded, uses_per_image, seeds)):
        plan = image_plan(blocks, tpl, exp, uses, seed, separator=separator, background=background,
                          with_additions=with_additions, keep_loras=keep_loras, errors=errors)
        if plan is not None:
            result[i] = plan
    return result


def has_additions(plans):
    """True when any plan has any block addition (the infotext record is needed)."""
    return any(any(any(region) for region in tab) for plan in plans.values() for tab in plan.additions)
