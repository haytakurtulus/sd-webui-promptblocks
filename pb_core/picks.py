# Picks of random tokens (design notes section 15): infotext summary and "Pin last picks".
# Pure Python, no WebUI imports. The picks list is what the engine recorded (expand(..., picks=[...])).
import random  # only for the old Couple-regions path (expand_one), until design notes 54 step 3c
import re
from collections import deque

from . import expansion, parser
from . import regions as region_rules
from .subs import get_sub

CATEGORY = "category"
SLOT = "slot"


def _slot_label(p):
    return p["name"] + parser.SLOT_DRAW_SEPARATOR + p["slot"]


def regions_of(settings):
    """The `regions` dict ({"separator", "background"}) for Couple Basic `settings` (couple.parse_args
    shape), or None (no settings). generate.process and the preview both build it here."""
    if not settings:
        return None
    return {"separator": settings["separator"], "background": settings["background"]}


def uses_old_regions(prompt, regions):
    """True when `prompt` is expanded on the OLD Couple-regions path (regions.expand_regions, random.Random):
    `regions` is a dict (Couple Basic settings; missing separator = new line) and its separator occurs in
    the prompt. Design notes 54.11 step 3b: generate and preview both decide with this one function, so
    they never disagree; everything else (Couple off, or on without a separator in the prompt) is engine v2.
    Step 3c moves the Couple path to engine v2 too."""
    if not isinstance(regions, dict) or not isinstance(prompt, str):
        return False
    sep = regions.get("separator", "\n")
    return isinstance(sep, str) and bool(sep) and sep in prompt


def expand_one(prompt, blocks, seed, regions=None):
    """One positive prompt (main or hires) of one image with every record: an expansion.Positive.
    Engine v2 (expansion.expand_positive, scope pos/main, no Couple lines, no region marker) unless
    uses_old_regions(prompt, regions): then the old regions.expand_regions with a random.Random seeded with `seed`
    (picks / uses / ban events / chance events carry a "region" index; `occupied` is None = not known).
    Generate (expand_recorded) and the preview call this same function. May raise parser.BlockCycleError."""
    if not uses_old_regions(prompt, regions):
        return expansion.expand_positive(prompt, blocks, seed)
    r = expansion.Positive(text="", occupied=None)
    r.text = region_rules.expand_regions(
        prompt, blocks, random.Random(seed), separator=regions.get("separator", "\n"),
        background=regions.get("background"), trace=r.trace, picks=r.picks, uses=r.uses,
        ban_events=r.ban_events, chance_events=r.chance_events)
    return r


def expand_recorded(prompts, rng_seeds, blocks, uses=None, ban_events=None, regions=None, occupied=None):
    """Expand each positive prompt with its image's Block seed (expand_one: LoRA on), recording per image
    the depth-0 picks and the sub-block trace. Returns three index-aligned lists (expanded, picks,
    traces). May raise parser.BlockCycleError.
    `uses`: if a list, one list of block uses per image (section 31a) is appended to it, index-aligned
    with the returned lists. `ban_events`: likewise, one ban events list per image (section 38).
    `occupied`: likewise, the survivors' occupied map per image ({slot: set of occupiers}; None for an
    image on the old Couple-regions path).
    `regions` (section 52): None, or a dict {"separator": str, "background": None | "first" | "last"}
    (missing keys: new line / None); see expand_one / uses_old_regions."""
    expanded, all_picks, traces = [], [], []
    for prompt, seed in zip(prompts, rng_seeds):
        r = expand_one(prompt, blocks, seed, regions)
        expanded.append(r.text)
        all_picks.append(r.picks)
        traces.append(r.trace)
        if uses is not None:
            uses.append(r.uses)
        if ban_events is not None:
            ban_events.append(r.ban_events)
        if occupied is not None:
            occupied.append(r.occupied)
    return expanded, all_picks, traces


def summary(picks, trace):
    """Readable summary for infotext, e.g. "PCharacter=saber, saber*outfit=dress; subs: saber.sword".
    The picks part lists every recorded pick in order. The "subs:" part lists the sub-blocks from the
    trace (parent, sub) de-duplicated in order, without the ones already shown as a depth-0 slot pick.
    Each part is omitted when empty; "" when there is nothing at all. Picks a ban silenced (section 38,
    "silenced": True) are left out: the summary shows the final picks only."""
    items = []
    shown = set()
    for p in picks or []:
        if p.get("silenced"):
            continue
        if p.get("kind") == CATEGORY:
            items.append(f'{p["category"]}={p["block"]}')
        elif p.get("kind") == SLOT:
            items.append(f'{_slot_label(p)}={p["sub"]}')
            shown.add((p["name"], p["sub"]))
    subs = []
    for parent, sub in trace or []:
        if (parent, sub) in shown:
            continue
        s = parent + parser.SUB_SEPARATOR + sub
        if s not in subs:
            subs.append(s)
    parts = []
    if items:
        parts.append(", ".join(items))
    if subs:
        parts.append("subs: " + ", ".join(subs))
    return "; ".join(parts)


def pin_prompt(prompt, picks, blocks):
    """Replace the random depth-0 tokens of `prompt` with the recorded picks: %Category / %Category?NN ->
    ~block, ~name*slot -> ~name.sub. Picks are consumed in order per kind (FIFO per category, FIFO per
    (name, slot)). A token with no remaining pick is left alone; a pick whose block / sub-block no longer
    exists in `blocks`, or a silenced pick (section 38, block / sub None), is consumed but its token is
    left alone, except:
    - a lost / dropped chance pick (section 43, "chance_lost"): its %Category?NN token is removed with its
      separator (parser.clean_removed; counted as replaced; a plain %Category token there is left alone);
    - a ban-silenced category pick (engine v2: "silenced" without "chance_lost", design notes 54.8 (3) /
      54.11 R6): its %Category / %Category?NN token is removed with its OWN comma separator only (the
      trailing ", ", or the preceding one when it is the last item on its line; remove_silenced), never a
      line break or a Couple separator, so the pinned prompt keeps its line structure (counted as replaced).
    %Category and %Category?NN share one queue. Returns (new_prompt, n_replaced)."""
    queues = {}
    for p in picks or []:
        if p.get("kind") == CATEGORY:
            key = (CATEGORY, p.get("category"))
        elif p.get("kind") == SLOT:
            key = (SLOT, p.get("name"), p.get("slot"))
        else:
            continue
        queues.setdefault(key, deque()).append(p)
    count = 0
    removed = silenced = False

    def fn(symbol, name, sub, slot, chance):
        nonlocal count, removed, silenced
        if symbol == parser.CATEGORY_SYMBOL:
            q = queues.get((CATEGORY, name))
            if not q:
                return None
            p = q.popleft()
            if p.get("chance_lost"):
                if chance is None:
                    return None
                count += 1
                removed = True
                return parser.REMOVED
            if p.get("silenced"):
                count += 1
                silenced = True
                return _SILENCED
            block = p.get("block")
            if (not isinstance(block, str) or not parser.is_valid_name(block)
                    or not isinstance(blocks.get(block), dict)):
                return None
            count += 1
            return parser.BLOCK_SYMBOL + block
        if slot is None:
            return None
        q = queues.get((SLOT, name, slot))
        if not q:
            return None
        picked = q.popleft().get("sub")
        parent = blocks.get(name)
        if not isinstance(picked, str) or not isinstance(parent, dict) or get_sub(parent, picked) is None:
            return None
        count += 1
        return parser.BLOCK_SYMBOL + name + parser.SUB_SEPARATOR + picked

    new = parser.replace_tokens(prompt, fn, with_chance=True)
    if silenced:
        new = remove_silenced(new)
    return (parser.clean_removed(new) if removed else new), count


# Mark of a ban-silenced %Category token in pin_prompt (never in a prompt: a control character).
_SILENCED = "\x01"
_S = re.escape(_SILENCED)
_NUM = r"(?::\s*[-+]?(?:\d+\.?\d*|\.\d+)\s*)?"
# An attention group that holds only the mark (optionally with a weight): goes as a whole.
_SILENCED_GROUP = re.compile(r"\([ \t]*" + _S + r"[ \t]*" + _NUM + r"\)|\[[ \t]*" + _S + r"[ \t]*" + _NUM + r"\]")
_SILENCED_TRAILING = re.compile(_S + r"[ \t]*,[ \t]*")
_SILENCED_LAST = re.compile(r"(?:[ \t]*,)?[ \t]*" + _S + r"[ \t]*(?=\r?\n|\Z)")
_SILENCED_ALONE = re.compile(_S + r"[ \t]*")


def remove_silenced(text):
    """`text` without the _SILENCED marks of pin_prompt (design notes 54.11 R6), each with its own comma
    separator: the trailing ", " when there is one; else (the last item on its line) the preceding ","
    with its spaces; else just the mark and the spaces after it. Line breaks and every other text (so a
    Couple separator too) are never removed; a line left empty stays an empty line. An attention group
    holding only the mark ("(%PChar:1.2)") goes as a whole."""
    while True:
        t = _SILENCED_GROUP.sub(_SILENCED, text)
        if t == text:
            break
        text = t
    while True:
        t = _SILENCED_TRAILING.sub("", text)
        if t == text:
            break
        text = t
    return _SILENCED_ALONE.sub("", _SILENCED_LAST.sub("", text))


def pin_response(prompt, stored, blocks, generated):
    """Body of POST /promptblocks/pin: {prompt, replaced, available, generated}. `stored` is the
    recorded picks list of the tab (None = nothing recorded), `generated` whether a Generate ran in
    that tab (design notes 23b)."""
    stored = stored if isinstance(stored, list) else []
    new_prompt, n = pin_prompt(prompt, stored, blocks)
    return {"prompt": new_prompt, "replaced": n, "available": len(stored), "generated": bool(generated)}
