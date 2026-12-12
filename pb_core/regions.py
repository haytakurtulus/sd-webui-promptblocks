"""Region expansion (design notes section 52, step A): a prompt split into regions (lines), each expanded as
its own depth-0 prompt, with an optional common (background) region. Pure Python, no WebUI imports and no
knowledge of Forge Couple: the caller decides the separator and which line (if any) is the common one.

Rules (section 52 spec):
- The prompt is split on the exact `separator` string; every piece is a region, empty ones included, and the
  result joins the expanded pieces back with the same separator (so the region count never changes).
- With background "first" / "last" that line is the common region. It is expanded first, then the other
  lines in text order, all with the ONE given rng.
- Slots: a region's occupancy is its own (parser.slot_occupiers, incl. the own-slot exception) plus the
  common region's (its explicit calls and the slots its won %Category?NN picks take). The common region sees
  only its own; regions never see each other's.
- Bans: the bans of every block used in the common region are active from the start in every other region
  (parser.expand(bans=...)); a region's own bans stay inside it; the common region sees no region bans.
- LoRA: every block LoRA once for the whole prompt, in order of first use (expansion order), appended to
  the end of the LAST piece's text (never as a new piece).
- Records (picks / uses / ban events / chance events) are returned in text order of the pieces, with a
  "region" index; the trace stays in expansion order.
- No separator in the prompt: exactly parser.expand (same text, same rng use, same records).
"""
from . import bans as ban_rules
from . import parser
from .lora import block_lora

FIRST = "first"
LAST = "last"
BACKGROUNDS = (None, FIRST, LAST)
REGION_KEY = "region"


def _check(separator, background):
    if not isinstance(separator, str) or not separator:
        raise ValueError("region separator must be a non-empty string")
    if background not in BACKGROUNDS:
        raise ValueError(f"background must be None, {FIRST!r} or {LAST!r}")


def split_regions(prompt, separator="\n"):
    """The pieces of `prompt` split on the exact `separator` string (empty pieces kept)."""
    _check(separator, None)
    return prompt.split(separator)


def common_index(n_lines, background):
    """Index of the common line among `n_lines` pieces for `background` (None when there is none)."""
    if background == FIRST:
        return 0
    if background == LAST:
        return n_lines - 1
    return None


def _merge(*occupancies):
    # {slot: set of occupiers} union of parser.slot_occupiers()-shaped dicts.
    result = {}
    for occ in occupancies:
        for slot, who in occ.items():
            result.setdefault(slot, set()).update(who)
    return result


def _chance_takes(chance_events):
    # {slot: {(block, None)}} of the depth-0 %Category?NN picks that took a slot (section 43), as the parser
    # counts them for the rest of the prompt. A pick that a ban silenced only after the slot was settled
    # still occupies it (as in a single prompt); its block is unknown then, so it counts for every block.
    result = {}
    for e in chance_events:
        if e.get("takes") and e.get("slot") is not None:
            result.setdefault(e["slot"], set()).add((e.get("block") or "", None))
    return result


def _append_loras(text, loras):
    # LoRA texts joined with ", " at the end of `text`; trailing whitespace and one trailing "," of the
    # text are dropped first so no empty ", ," item appears. A blank text gets just the LoRAs.
    if not loras:
        return text
    joined = parser.SUB_JOINER.join(loras)
    base = text.rstrip()
    if base.endswith(","):
        base = base[:-1].rstrip()
    return base + parser.SUB_JOINER + joined if base else joined


def _tag(entries, region, target):
    # Copies of `entries` with the region index added, appended to the caller's list `target`.
    if target is None:
        return
    for e in entries:
        target.append({**e, REGION_KEY: region})


def expand_regions(prompt, blocks, rng, *, separator="\n", background=None, lora=True, trace=None,
                   picks=None, uses=None, ban_events=None, chance_events=None):
    """Expand `prompt` region by region (module docstring). Returns the expanded text.

    `separator`: the exact region separator (non-empty string; ValueError otherwise). `background`: None,
    "first" or "last" (ValueError otherwise): which piece is the common region. `lora`: as parser.expand
    (False = no block LoRA at all). Raises parser.BlockCycleError like parser.expand.

    Records (each a list or None): `trace` gets parser's (parent, sub) tuples unchanged, in EXPANSION order
    (common region first; no region index: the tuple shape is kept). `picks`, `uses`, `ban_events` and
    `chance_events` get parser's dicts plus "region": the region's index among the NON-common pieces in text
    order (0, 1, ...; the same as the [SEP] part index), or None for the common region. They are appended in
    TEXT order of the pieces (with background "last" the common piece's records come last), so
    picks.pin_prompt's first-in-first-out per category matches the tokens of the text. Within one piece the
    parser's order is kept. The rng and the LoRA order still follow the expansion order.

    A prompt without `separator` (one piece) is expanded by parser.expand directly, whatever `background`:
    same text, same rng use, same records (no "region" key)."""
    _check(separator, background)
    if separator not in prompt:
        return parser.expand(prompt, blocks, rng, trace=trace, lora=lora, picks=picks, uses=uses,
                             ban_events=ban_events, chance_events=chance_events)
    lines = prompt.split(separator)
    common = common_index(len(lines), background)
    others = [i for i in range(len(lines)) if i != common]
    region_of = {i: k for k, i in enumerate(others)}
    region_of[common] = None
    order = ([common] if common is not None else []) + others

    out = list(lines)
    used = []  # block names in order of first use, over all regions (LoRA order)
    common_occ, common_bans = {}, {}
    records = {}  # line index -> (picks, uses, ban_events, chance_events) of that line
    for i in order:
        is_common = i == common
        own = parser.slot_occupiers(lines[i], blocks)
        occupied = own if is_common else _merge(own, common_occ)
        pk, us, ev, ce = [], [], [], []
        out[i] = parser.expand(lines[i], blocks, rng, trace=trace, occupied=occupied, lora=False, picks=pk,
                               uses=us, ban_events=ev, chance_events=ce,
                               bans=None if is_common else common_bans)
        if is_common:
            common_occ = _merge(own, _chance_takes(ce))
            common_bans = ban_rules.used_bans(blocks, us)
        for u in us:
            name = u.get("block")
            if name not in used:
                used.append(name)
        records[i] = (pk, us, ev, ce)
    for i in range(len(lines)):  # records in TEXT order of the lines (pin_prompt's FIFO matches the text)
        pk, us, ev, ce = records[i]
        region = region_of[i]
        _tag(pk, region, picks)
        _tag(us, region, uses)
        _tag(ev, region, ban_events)
        _tag(ce, region, chance_events)
    if lora:
        loras = [t for t in (block_lora(blocks.get(n)) for n in used) if t is not None]
        out[-1] = _append_loras(out[-1], loras)
    return separator.join(out)
