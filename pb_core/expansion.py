"""The ONE place that decides key scopes for every runtime expansion (design notes 54.1 / 54.11, step 3a).
Pure Python, no WebUI / gradio imports. Wired in by steps 3b / 3c: generate / adetailer / ad_regions /
preview / picks / formsave / create / health call this module, the Forge Couple path included
(expand_positive(couple=...) -> engine.expand_lines).

Scopes (engine.expand(scope=...) parts; see the KEY GRAMMAR in engine.py):
    positive prompt (and hires positive)       ("pos", "main")      Couple lines: ("pos",) + line role
    negative prompt (and hires negative)       ("neg", "main")
    ADetailer text of block B, tab t           ("ad", "all", B, "tab{t}")     no Couple region
    ... routed to Couple region k              ("ad", "r{k}", B, "tab{t}")
Each scope draws its own keyed numbers, so the positive, negative and every ADetailer text are
independent (54.1, P1), and a text keeps its picks whatever else is in the prompt.
"""

from dataclasses import dataclass, field

from . import engine

POS = "pos"
NEG = "neg"
AD = "ad"
MAIN = "main"


@dataclass
class Positive:
    """Result of expand_positive(). `structure` is engine.expand_lines' structure (None without Couple);
    the lists / dict are the engine's records (same shapes as engine.expand's out-parameters);
    `occupied` is the survivors' occupied map ({slot: set of occupiers}, engine occupied_out)."""
    text: str
    structure: dict = None
    picks: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    uses: list = field(default_factory=list)
    ban_events: list = field(default_factory=list)
    chance_events: list = field(default_factory=list)
    occupied: dict = field(default_factory=dict)


def pos_scope():
    return (POS, MAIN)


def neg_scope():
    return (NEG, MAIN)


def ad_scope(block, tab, region=None):
    """Scope parts of block `block`'s ADetailer text for tab `tab` (int index, adetailer.TABS),
    in Couple region `region` (int k, None = not routed to a region)."""
    return (AD, "all" if region is None else f"r{region}", block, f"tab{tab}")


def expand_positive(prompt, blocks, seed, couple=None, marker=None, occupied=None):
    """Expand one positive prompt (main or hires) with LoRAs, recording everything. Returns Positive.

    couple=None: engine.expand, scope ("pos", "main"); `marker` is the 54.7 "Region marker in blocks" word
    (written as a new line in block texts on this Couple-off path), `occupied` slots occupied from outside.
    couple = {"separator": active Couple separator, "background": None | "first" | "last"} (Basic mode
    on): engine.expand_lines, domain ("pos",); `structure` is its structure ("single" or "regions").
    expand_lines has no outside-occupied input, so `occupied` together with `couple` -> ValueError.
    Raises parser.BlockCycleError like the engine."""
    r = Positive(text="")
    rec = dict(picks=r.picks, trace=r.trace, uses=r.uses, ban_events=r.ban_events, chance_events=r.chance_events,
               occupied_out=r.occupied)
    if couple is None:
        r.text = engine.expand(prompt, blocks, seed, scope=pos_scope(), lora=True, marker=marker, occupied=occupied,
                               **rec)
        return r
    if occupied:
        raise ValueError("occupied= is not supported with couple= (Couple lines start empty)")
    if not isinstance(couple, dict):
        raise TypeError("couple must be None or a dict with 'separator' and 'background'")
    r.text, r.structure = engine.expand_lines(prompt, blocks, seed, separator=couple.get("separator"),
                                              background=couple.get("background"), marker=marker,
                                              scope=(POS,), lora=True, **rec)
    return r


def expand_negative(prompt, blocks, seed, marker=None):
    """Expand one negative prompt (main or hires): scope ("neg", "main"), no LoRA, no forced picks, no
    outside slots. `marker`: the 54.7 "Region marker in blocks" word, written as a new line in block texts
    (54.9 4.3: it never reaches the model as literal text; template untouched; None / blank = unset).
    Returns (text, ban_events). Raises parser.BlockCycleError like the engine."""
    events = []
    text = engine.expand(prompt, blocks, seed, scope=neg_scope(), lora=False, ban_events=events, marker=marker)
    return text, events


def ad_text(text, blocks, seed, *, block, tab, region=None, forced, occupied, bans, ban_events=None, marker=None):
    """One ADetailer text of block `block` for tab `tab` (and Couple region `region`, None = not routed),
    expanded in its own scope ad_scope(block, tab, region): no LoRA, nested_chance=True (a %Cat?NN rolls
    but never takes / checks a slot and reports no chance event, as adetailer.resolve_text today),
    `forced` {category: block} (engine.first_uses of the image / line uses), `occupied` the slots of the
    main prompt / line it belongs to (inherited: steers slotted sub-blocks and *slot pools), `bans` the
    image's ban set ({banner: tokens}, active from the start). `forced` / `occupied` / `bans` are required
    keywords (None = none) so a caller cannot forget the inherited state. `ban_events`: list, appended to.
    `marker`: as expand_negative (written as a new line in block texts reached from the ADetailer text).
    Returns the text stripped. Raises parser.BlockCycleError like the engine."""
    return engine.expand(text, blocks, seed, scope=ad_scope(block, tab, region), lora=False, forced=forced,
                         occupied=occupied, bans=bans, ban_events=ban_events, nested_chance=True,
                         marker=marker).strip()


def check(text, blocks, *, lora=True, seed=0, decisions_out=None, cache=None):
    """Save-time / health check expansion: engine.expand(text, blocks, seed, apply_bans=False) in the
    positive scope (no bans, no chance rolls; every %Cat?NN expands as plain %Cat). `seed` defaults to 0
    (save-time checks use only that, CLAUDE.md 2b); the health check may try more seeds while
    `decisions_out` (see engine.expand) reports that the result depends on the seed.
    `cache`: engine.expand's cache (one dict per unchanged blocks dict, e.g. one health report).
    Returns the text; raises parser.BlockCycleError (nesting deeper than MAX_DEPTH) like today."""
    return engine.expand(text, blocks, seed, scope=pos_scope(), lora=lora, apply_bans=False,
                         decisions_out=decisions_out, cache=cache)
