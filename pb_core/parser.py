import re

from .lora import block_lora
from .subs import DEFAULT_CHANCE, block_slot, get_sub, normalize_subs, sub_chance
from .weights import block_weight, category_pool, in_category, is_active

BLOCK_SYMBOL = "~"
CATEGORY_SYMBOL = "%"
SUB_SEPARATOR = "."
SLOT_DRAW_SEPARATOR = "*"
CHANCE_SEPARATOR = "?"
MAX_DEPTH = 5
NAME_PATTERN = r"[A-Za-z][A-Za-z0-9_]*"
SUB_JOINER = ", "
# Ban path only (design notes 38): what a silenced token returns until _clean() removes it together with
# one neighbouring "," separator. Never left in the output of expand().
_SILENT = "\x00"

# ~name, ~name.sub, ~name*slot, %Category or %Category?NN. The ".sub" / "*slot" part only belongs to the token when a
# valid name follows the separator (so "~saber." / "~saber*" is block saber + a literal "." / "*").
# A token has at most one of the two parts: "~a.b*c" is ~a.b + literal "*c", "~a*b.c" is ~a*b + ".c".
# %Category never takes a ".sub" or "*slot" part. Its "?NN" part (design notes 43) is a whole number 1..100
# not followed by a letter, digit, "_" or ".digit"; any other "?..." after it is literal text.
# Groups: 1 = "~", 2 = block name, 3 = sub name (or None), 4 = slot name (or None),
#         5 = "%", 6 = category name, 7 = chance digits (or None).
_TOKEN = re.compile(
    "(" + re.escape(BLOCK_SYMBOL) + ")(" + NAME_PATTERN + ")"
    "(?:" + re.escape(SUB_SEPARATOR) + "(" + NAME_PATTERN + ")"
    "|" + re.escape(SLOT_DRAW_SEPARATOR) + "(" + NAME_PATTERN + "))?"
    "|(" + re.escape(CATEGORY_SYMBOL) + ")(" + NAME_PATTERN + ")"
    "(?:" + re.escape(CHANCE_SEPARATOR) + r"(100|[1-9][0-9]?)(?!\w|\.\d))?"
)


def _parts(m):
    # (symbol, name, sub) of a _TOKEN match; sub is None for ~name, ~name*slot and %Category.
    # The slot part of ~name*slot is read with _slot_part().
    if m.group(1):
        return m.group(1), m.group(2), m.group(3)
    return m.group(5), m.group(6), None


def _slot_part(m):
    # Slot name of a ~name*slot match (section 10), else None.
    return m.group(4) if m.group(1) else None


def _chance_part(m):
    # NN (int 1..100) of a %Category?NN match (section 43), else None.
    return int(m.group(7)) if m.group(7) else None


def has_chance_token(text):
    """True if `text` itself (no block texts) contains a %Category?NN token (section 43)."""
    return CHANCE_SEPARATOR in text and any(m.group(7) for m in _TOKEN.finditer(text))


def slot_draw_candidates(block, slot):
    """Names of the usable sub-blocks of `block` whose slot is `slot`, in stored order, regardless of
    their mode (section 10). [] if none."""
    return [s["name"] for s in normalize_subs(block) if s["slot"] == slot]


def is_valid_name(s):
    return re.fullmatch(NAME_PATTERN, s) is not None


def category_error(c):
    """Save / create message for a stripped Category value, or None when it is valid (design notes 33 D)."""
    if not c:
        return "Category is empty."
    if not is_valid_name(c):
        return f"Invalid category: `{c}` (must start with a letter; letters, digits, _)"
    return None


class BlockCycleError(Exception):
    pass


def _pick(pool, blocks, rng):
    # Equal weights -> rng.choice exactly as before weights existed, so old seeds keep their picks.
    weights = [block_weight(blocks[k]) for k in pool]
    if all(w == weights[0] for w in weights):
        return rng.choice(pool)
    return rng.choices(pool, weights=weights, k=1)[0]


def slot_occupiers(prompt, blocks):
    """Who occupies each slot in `prompt` (design notes section 4, Rule 1 + own-slot exception).
    Returns {slot: set of occupiers}; an occupier is the tuple (name, None) for an explicit ~name call
    whose block has a slot, (parent, sub) for an explicit ~parent.sub call whose sub-block has one, or
    (parent, "*slot") for a ~parent*slot slot draw (section 10) that has at least one candidate (sub
    names cannot contain "*", so this occupier never equals a (parent, sub) or (parent, None) one).
    %Category tokens and unknown tokens never occupy a slot. Only the given string is scanned (no
    nested block texts)."""
    result = {}
    for m in _TOKEN.finditer(prompt):
        symbol, name, sub = _parts(m)
        if symbol != BLOCK_SYMBOL:
            continue
        block = blocks.get(name)
        if not isinstance(block, dict):
            continue
        draw = _slot_part(m)
        if draw is not None:
            if slot_draw_candidates(block, draw):
                result.setdefault(draw, set()).add((name, SLOT_DRAW_SEPARATOR + draw))
            continue
        if sub is None:
            slot = block_slot(block)
        else:
            s = get_sub(block, sub)
            slot = s["slot"] if s is not None else None
        if slot is not None:
            result.setdefault(slot, set()).add((name, sub))
    return result


def occupied_slots(prompt, blocks):
    """Slots occupied by explicit calls in `prompt` (design notes section 4, Rule 1): the slot of every
    ~block whose block has one, of every ~parent.sub whose sub-block has one, and the slot of every
    resolvable ~parent*slot slot draw (section 10). %Category tokens and
    unknown tokens never occupy a slot. Only the given string is scanned (no nested block texts).
    Returns a set of slot names (the own-slot exception is not applied here)."""
    return set(slot_occupiers(prompt, blocks))


def _occupied_for(name, occupied):
    # Slots occupied for block `name`. A plain set (explicit `occupied` argument) applies to every block.
    # A dict from slot_occupiers(): a slot counts only if some occupier is not the block-level ~name
    # call itself (own-slot exception).
    if not isinstance(occupied, dict):
        return occupied
    own = (name, None)
    return {slot for slot, who in occupied.items() if any(o != own for o in who)}


def _random_wins(sub, rng):
    # The one draw of a Random sub-block (section 3 / 4 Phase A): rng.random() < chance / 100
    # (section 14). Chance 50 gives exactly rng.random() < 0.5, so default subs keep every old result.
    return rng.random() < sub_chance(sub) / 100


def _choose_slotted(sub_list, occupied, rng):
    # Phase A + slot choice (Rule 2). Returns the names of the slotted sub-blocks to add.
    # List order: occupied slot -> skipped, no draw; include -> candidate; exclude -> never;
    # random -> one draw, candidate if it wins. Then per slot (order of first appearance):
    # 1 candidate -> it, no RNG; 2+ -> rng.choice. No slotted subs -> no RNG at all.
    pools = {}
    for s in sub_list:
        slot = s["slot"]
        if slot is None:
            continue
        pool = pools.setdefault(slot, [])
        if slot in occupied or s["mode"] == "exclude":
            continue
        if s["mode"] == "random" and not _random_wins(s, rng):
            continue
        pool.append(s["name"])
    chosen = set()
    for pool in pools.values():
        if len(pool) == 1:
            chosen.add(pool[0])
        elif len(pool) > 1:
            chosen.add(rng.choice(pool))
    return chosen


def _claim_lora(name, block, added):
    # Section 9: the block's LoRA text if it has one and it was not added yet in this top-level expand()
    # call (then it is marked as added), else None. Claimed when an insertion of the block STARTS, so for
    # nested insertions of the same block the outermost one carries it. No RNG.
    # `added` is None when LoRA insertion is off for this call (section 13, negative prompts).
    if added is None:
        return None
    lora = block_lora(block)
    if lora is None or name in added:
        return None
    added.add(name)
    return lora


def _append_lora(text, lora):
    # Literal append with the joiner; an empty insertion gives just the LoRA (no leading ", ").
    if lora is None:
        return text
    return text + SUB_JOINER + lora if text.strip() else lora


def _record_use(uses, name, via, depth, **extra):
    # Section 31a rule 1: one entry per block use, in the order the insertions START (outer before
    # inner). "Used" is the LoRA rule: any part of the block is inserted. Never touches the RNG.
    if uses is not None:
        uses.append({"block": name, "via": via, "depth": depth, **extra})


def _expand_block(name, block, blocks, rng, depth, trace, occupied, added, uses=None, forced=None, ban=None):
    # Parent text first (all its RNG use), then slotted sub-blocks are chosen (Phase A, see
    # _choose_slotted), then all sub-blocks in stored order (Phase B): a slot-less sub behaves as in
    # section 3 (Include/Exclude use no RNG; Random draws rng.random() < chance / 100, section 14); a
    # chosen slotted sub is expanded at its position. A block without slotted subs consumes exactly the RNG it did before
    # slots existed; a block without sub-blocks returns exactly its expanded text.
    # The block's LoRA (section 9) is appended last, after the text and the automatic sub-blocks.
    lora = _claim_lora(name, block, added)
    own = block.get("text")  # a missing / non-string text (hand-edited data) counts as ""
    text = _expand(own if isinstance(own, str) else "", blocks, rng, depth + 1, trace, occupied, added,
                   uses=uses, forced=forced, ban=ban)
    sub_list = normalize_subs(block)
    chosen = _choose_slotted(sub_list, _occupied_for(name, occupied), rng)
    parts = [text]
    for s in sub_list:
        if s["slot"] is not None:
            if s["name"] not in chosen:
                continue
        elif s["mode"] == "exclude":
            continue
        elif s["mode"] == "random" and not _random_wins(s, rng):
            continue
        if trace is not None:
            trace.append((name, s["name"]))
        parts.append(_expand(s["text"], blocks, rng, depth + 1, trace, occupied, added, uses=uses,
                             forced=forced, ban=ban))
    if len(parts) == 1:
        return _append_lora(text, lora)
    return _append_lora(SUB_JOINER.join(p for p in parts if p.strip()), lora)


def expand(prompt, blocks, rng, depth=0, trace=None, occupied=None, *, lora=True, picks=None, uses=None,
           forced=None, apply_bans=True, ban_events=None, bans=None, chance_events=None, nested_chance=False):
    """Expand ~name, ~name.sub, ~name*slot, %Category and %Category?NN tokens. Unknown tokens are left untouched (as
    a whole, including a ".sub" / "*slot" part). If `trace` is a list, (parent, sub) is appended for
    every sub-block that was added automatically or drawn by ~parent*slot (not for direct ~parent.sub
    calls).

    `occupied` (section 4): when None it is computed once from `prompt` at depth 0 (the top-level
    prompt) as slot_occupiers() and empty at deeper levels; recursion passes it down unchanged, so
    slots named only inside block texts never occupy anything. With the computed per-occupier dict, a
    block's own ~X call does not occupy X's slot for X itself (own-slot exception). A plain set of slot
    names passed by the caller is occupied unconditionally for every block (no exception).

    Block LoRA (section 9): whenever any part of block X is inserted (~X, a %Category pick of X,
    ~X.sub, ~X*slot, or X reached through another block's text), X's "lora" text is appended literally with
    ", " at the end of that insertion, at most once per block per call of this function.

    `lora=False` (keyword only, section 13; used for negative prompts) inserts no block LoRA at all. The
    output and the RNG consumption are then identical to the same blocks without any "lora" field.

    `picks` (keyword only, section 15): if a list, one dict is appended, in text order, for every random
    token of the given `prompt` string itself (depth 0) that resolved:
    %Category -> {"kind": "category", "category": C, "block": B} and
    ~name*slot -> {"kind": "slot", "name": N, "slot": S, "sub": X}. Tokens inside block / sub-block
    texts, plain ~name, ~name.sub and tokens left untouched record nothing. A pool / slot with only one
    candidate is recorded too. Recording never changes the output or the RNG consumption.

    `uses` (keyword only, section 31a rule 1): if a list, one dict is appended for every block use at ANY
    depth, in the order the insertions start (a block before the blocks its text reaches): {"block": B,
    "via": "block" | "category" | "sub" | "slot", "depth": d} plus "category": C for a %C pick, "sub": S
    for ~B.S, "slot": S and "sub": X for a ~B*S draw. "Used" follows the LoRA rule above (any part of
    the block is inserted), whether or not LoRA insertion is on. Recording never changes the output or
    the RNG consumption.

    `forced` (keyword only, section 31a, ADetailer texts): a dict {category: block name}; a %category
    token whose category is a key and whose block exists resolves to that block without any RNG, at
    every depth. Other categories pick as usual. None (the default) changes nothing.

    Bans (section 38, keyword `apply_bans`, default True): when no block that `prompt` can reach has a
    non-empty "bans" list (bans.reaches_bans), this is exactly the expansion without bans (same output,
    same RNG use: the fast path). Otherwise the ban path runs (_expand_with_bans): banned blocks are kept
    out of %Category pools, banned calls are silenced (empty output, one neighbouring "," removed; not
    "used": no LoRA, no `uses` entry, no bans of their own). A silenced depth-0 random token is recorded in
    `picks` with "block" / "sub" None and "silenced": True. Depth-0 %Category picks are chosen first
    (selection pass, text order, each pool minus the bans active so far), then ONE fix-up pass runs left
    to right (_fix_up): a pick banned by a selection pick further right is redrawn once from its pool
    minus all active bans (weights of the rest unchanged; empty pool -> silenced); when the earlier pick
    bans that later pick back (mutual ban), the earlier one stays and the later one is redrawn (left
    wins). Redraws use the RNG after all selection draws and before the expansion; a redrawn block's bans
    never cause another redraw and apply only to what is expanded after its token. `picks` holds the
    final (redrawn) blocks. `ban_events`: if a list, one dict per ban
    effect is appended (bans.ban_lines() formats them). `apply_bans=False` ignores every ban field
    (save-time cycle checks, health) and `bans`.

    `bans` (keyword only, section 38 step 4, ADetailer texts): {banner name: list of ban tokens} active
    from the start, e.g. the ban set of the image's positive prompt (bans.used_bans). A non-empty set
    always takes the ban path; None / {} / only empty lists change nothing (the fast-path rule above).

    Chance tokens %Category?NN (section 43): a prompt that reaches one (bans.reaches_chance) takes the ban
    path too. A depth-0 one rolls rng.random() < NN / 100 in the selection pass just before its draw (no
    roll for a `forced` category or an empty pool); lost -> silenced. Won -> drawn like %Category, and a
    pick whose block has a slot occupies it for the whole prompt as occupier (name, None); if the slot is
    already occupied by an explicit call or a chance pick further left, the pick is dropped (silenced, its
    bans inactive, no redraw). Checked at the draw and after the fix-up pass (_settle_chance); a pick
    that bans silence occupies nothing. Lost / dropped: `picks` entry with "block" None, "silenced" and
    "chance_lost" True. In deeper texts the roll happens when the token is reached: insert or nothing,
    never a slot. `apply_bans=False`: always expands, no roll.
    `chance_events` (keyword only): if a list, one dict per resolved depth-0 chance token is appended in
    text order: {"token", "state": "won" | "lost" | "dropped" | "banned", "block", "slot", "takes"}
    (see pb_core/chance.py). Recording changes nothing.
    `nested_chance=True` (keyword only, ADetailer texts): the chance tokens of `prompt` itself behave like
    those of deeper texts."""
    added = set() if lora else None
    if apply_bans:
        from . import bans as ban_rules  # imported here: bans.py imports this module
        initial = ban_rules.normalize_initial(bans)
        has_chance = ban_rules.reaches_chance(prompt, blocks)
        if initial or has_chance or ban_rules.reaches_bans(prompt, blocks):
            ban = ban_rules.BanState(ban_events, initial)
            ban.has_chance = has_chance
            ban.nested_chance = bool(nested_chance) or depth > 0
            ban.chance_events = chance_events
            return _expand_with_bans(prompt, blocks, rng, depth, trace, occupied, added, picks, uses, forced, ban)
    return _expand(prompt, blocks, rng, depth, trace, occupied, added, picks, uses=uses, forced=forced)


# ---- ban path (design notes 38, step 2) ----

def _resolvable(match, block):
    # True when a ~name / ~name.sub / ~name*slot match of an existing block would insert something (an
    # unknown sub-block or a slot without candidates is left untouched, so it is no use of the block).
    draw = _slot_part(match)
    if draw is not None:
        return bool(slot_draw_candidates(block, draw))
    sub = match.group(3)
    return sub is None or get_sub(block, sub) is not None


def _prescan(matches, blocks, ban):
    # Step 1 of the ban path: bans of the explicit depth-0 calls (~x, ~x.sub, ~x*slot) are active from
    # the start. Text order; a call already banned by an earlier accepted call adds no bans (it will be
    # silenced, so it is not used: the left one wins). Then one clean-up pass: an accepted call that a
    # call further right bans loses its bans (it is silenced too). Bounded, no further rounds.
    for m in matches:
        symbol, name, _ = _parts(m)
        if symbol != BLOCK_SYMBOL:
            continue
        block = blocks.get(name)
        if not isinstance(block, dict) or not _resolvable(m, block) or ban.covering(name, block):
            continue
        ban.add(name, block)
        ban.pre_added[m.start()] = name
    for key, name in list(ban.pre_added.items()):
        if ban.covering(name, blocks[name]):
            ban.remove(name)
            del ban.pre_added[key]


def _chance_wins(chance, category, blocks, rng, forced):
    # The one roll of a %category?NN token whose pool is not empty (section 43); a forced category wins
    # without RNG, a token without "?NN" (chance None) always "wins" without RNG.
    if chance is None:
        return True
    fixed = forced.get(category) if isinstance(forced, dict) else None
    if isinstance(fixed, str) and isinstance(blocks.get(fixed), dict):
        return True
    return rng.random() < chance / 100


def _ban_draw(ban, category, pool, blocks, rng, forced):
    # One %category pick under the active bans; None = silenced (the reason is noted in `ban`). %C banned
    # -> silenced. A forced pick (section 31a) is kept unless it is banned. Otherwise the pool loses its
    # banned blocks (weights of the rest unchanged) and the pick is drawn from the rest with _pick;
    # nothing left -> silenced. The caller adds the pick's own bans.
    token = CATEGORY_SYMBOL + category
    by = ban.category_banners(category)
    if by:
        ban.note("silenced", by, token=token)
        return None
    fixed = forced.get(category) if isinstance(forced, dict) else None
    if isinstance(fixed, str) and isinstance(blocks.get(fixed), dict):
        by = ban.covering(fixed, blocks[fixed])
        if by:
            ban.note("silenced", by, token=BLOCK_SYMBOL + fixed, via=token)
            return None
        return fixed
    kept, removed = [], []
    for n in pool:
        by = ban.covering(n, blocks[n])
        if by:
            removed.append((n, by))
        else:
            kept.append(n)
    if not kept:
        ban.note("silenced", [b for _, by in removed for b in by], token=token, empty=True)
        return None
    for n, by in removed:
        ban.note("kept_out", by, block=n, category=category)
    return _pick(kept, blocks, rng)


def _redraw(ban, entry, blocks, rng, forced, by, mutual_with=None):
    # One fix-up redraw of the depth-0 pick `entry` = [key, category, pool]: its current block (banned by
    # `by`) is dropped with its bans, then a new block is drawn from the pool minus ALL active bans with
    # _pick (weights of the rest unchanged). The token is silenced instead (step 2 wording) when %C itself
    # is banned, when every pool block is banned, or when the forced pick (section 31a; never drawn at
    # random) is banned; a forced pick that is not banned is taken without RNG. The new block's bans join
    # the active set for the later redraws of this pass and are moved to ban.late before the expansion
    # (see _fix_up). `mutual_with`: the earlier pick that kept its place (mutual ban, left wins).
    key, category, pool = entry
    old = ban.selected[key]
    ban.remove(old)
    ban.redrawn.add(key)
    token = CATEGORY_SYMBOL + category
    new = None
    banned_by = ban.category_banners(category)
    fixed = forced.get(category) if isinstance(forced, dict) else None
    if banned_by:
        ban.note("silenced", banned_by, token=token)
    elif isinstance(fixed, str) and isinstance(blocks.get(fixed), dict):
        banned_by = ban.covering(fixed, blocks[fixed])
        if banned_by:
            ban.note("silenced", banned_by, token=BLOCK_SYMBOL + fixed, via=token)
        else:
            new = fixed
    else:
        kept = []
        for n in pool:
            found = ban.covering(n, blocks[n])
            if found:
                banned_by.extend(found)
            else:
                kept.append(n)
        if kept:
            new = _pick(kept, blocks, rng)
        else:
            ban.note("silenced", banned_by, token=token, empty=True)
    ban.selected[key] = new
    if new is None:
        return
    ban.add(new, blocks[new])
    ban.late[key] = new
    details = {"block": old, "category": category, "new": new}
    if mutual_with is not None:
        details["mutual_with"] = mutual_with
    ban.note("redrawn", by, **details)


def _fix_up(order, blocks, rng, forced, ban):
    # Step 3 of the ban path (design notes 38): the fix-up pass, after the selection draws and before the
    # expansion. `order`: [key, category, pool] of every depth-0 %Category token that the selection pass
    # resolved, text order. ONE pass, left to right; each pick is redrawn at most once:
    #   for each pick P (in text order) that still has a block and was not redrawn yet:
    #     banners = the picks further right whose block was chosen by the selection pass (never a
    #               redrawn one) and whose bans cover P's block (by ~name or by its category);
    #     none -> P stays.
    #     some banner Q that P's bans do not cover -> P is redrawn (its own bans are dropped first, so a
    #               mutual conflict with another banner goes away with it).
    #     otherwise every banner is a mutual ban -> P stays (left wins) and each of them is redrawn
    #               instead, in text order.
    # A redraw draws from the token's pool minus ALL active bans (pre-scan bans of explicit calls,
    # selection picks, earlier redraws) with the weights of the rest unchanged; an empty pool silences the
    # token. RNG: the redraws consume random numbers in exactly this order, after every selection draw and
    # before the expansion, so a seed always gives the same result.
    # A redrawn block's own bans never trigger a redraw. They are honoured by the later redraws of this
    # pass and, at the expansion, take effect at the redrawn token's position: they apply to everything
    # expanded after it (texts, explicit calls and picks further right, which are then silenced) and
    # never to anything left of it (left wins). Hence ban.late: those bans leave the active set here and
    # _top_pick adds them back when the token is expanded.
    from . import bans as ban_rules
    for i, entry in enumerate(order):
        key = entry[0]
        cur = ban.selected.get(key)
        if cur is None or key in ban.redrawn:
            continue
        banners, mutual = [], []
        for later in order[i + 1:]:
            other = ban.selected.get(later[0])
            if other is None or later[0] in ban.redrawn or other == cur:
                continue
            if ban_rules.covers(ban_rules.block_bans(blocks[other]), cur, blocks[cur]):
                banners.append(other)
                if ban_rules.covers(ban_rules.block_bans(blocks[cur]), other, blocks[other]):
                    mutual.append(later)
        if not banners:
            continue
        if len(mutual) < len(banners):
            _redraw(ban, entry, blocks, rng, forced, banners)
        else:
            for later in mutual:
                if ban.selected.get(later[0]) is not None and later[0] not in ban.redrawn:
                    _redraw(ban, later, blocks, rng, forced, [cur], mutual_with=cur)
    for key, name in ban.late.items():
        ban.remove(name)


def _select(matches, blocks, rng, forced, ban, occupied):
    # Step 2 of the ban path: every depth-0 %Category token draws its block in text order, WITHOUT
    # expanding any text; each pick's bans are added before the next draw. ban.selected[start] = the
    # picked name, or None when silenced. Tokens without a pool are left for _expand (untouched).
    # Returns [key, category, pool] of the resolved picks in text order (for _fix_up).
    # Chance tokens (section 43): ban.chance[start] = {"token", "state", "slot"}; the roll comes first, a
    # lost or dropped one (slot already occupied) has ban.selected[start] = None and adds no bans.
    order = []
    for m in matches:
        symbol, category, _ = _parts(m)
        if symbol != CATEGORY_SYMBOL:
            continue
        pool = category_pool(blocks, category)
        if not pool:
            continue
        chance, info = _chance_part(m), None
        if chance is not None:
            if ban.nested_chance:
                continue  # rolled when reached, like the chance tokens of deeper texts
            info = ban.chance[m.start()] = {"token": m.group(0), "state": "won", "slot": None}
            if not _chance_wins(chance, category, blocks, rng, forced):
                info["state"] = "lost"
                ban.selected[m.start()] = None
                continue
        name = _ban_draw(ban, category, pool, blocks, rng, forced)
        ban.selected[m.start()] = name
        if name is None:
            if info is not None:
                info["state"] = "banned"
            continue
        if info is not None:
            slot = block_slot(blocks[name])
            if slot is not None and (slot in occupied or slot in _chance_slots(ban, m.start(), blocks)):
                info.update(state="dropped", slot=slot)
                ban.selected[m.start()] = None
                continue
        ban.add(name, blocks[name])
        order.append([m.start(), category, pool])
    return order


def _chance_slots(ban, key, blocks):
    # Slots of the chance picks (section 43) selected so far, other than the token at `key`.
    return {block_slot(blocks[ban.selected[k]]) for k in ban.chance
            if k != key and ban.selected.get(k) is not None}


def _chance_walk(matches, blocks, ban, occupied):
    # One walk over the depth-0 tokens in text order with the bans as they will be at the expansion
    # (bans of redrawn picks join at their token; a covered call / pick is silenced), except bans met
    # only inside texts. Returns ((key, slot) of the first chance pick whose slot is already occupied,
    # or None, and {slot: (key, name)} of the slots the chance picks take).
    from . import bans as ban_rules
    sim = ban_rules.BanState()
    sim.active = {n: list(entry) for n, entry in ban.active.items()}
    taken = {}
    for m in matches:
        key = m.start()
        symbol, name, _ = _parts(m)
        if symbol == BLOCK_SYMBOL:
            block = blocks.get(name)
            if not isinstance(block, dict) or not _resolvable(m, block):
                continue
            if sim.covering(name, block):
                if key in ban.pre_added:
                    sim.remove(name)
            elif key not in ban.pre_added:
                sim.add(name, block)
            continue
        name = ban.selected.get(key)
        if name is None:
            continue
        late = key in ban.late
        if sim.covering(name, blocks[name]):
            if not late:
                sim.remove(name)
            continue
        if key in ban.chance:
            slot = block_slot(blocks[name])
            if slot is not None:
                if slot in occupied or slot in taken:
                    return (key, slot), taken
                taken[slot] = (key, name)
        if late:
            sim.add(name, blocks[name])
    return None, taken


def _settle_chance(matches, blocks, ban, occupied):
    # Section 43, after the fix-up pass: drops chance picks whose slot is already occupied (the first one
    # in text order, then the walk is repeated because its bans are gone; at most one round per chance
    # token) and returns `occupied` plus the slots the remaining chance picks occupy, as occupiers
    # (name, None). ban.chance gets the final state / slot / "takes". No RNG.
    while True:
        conflict, taken = _chance_walk(matches, blocks, ban, occupied)
        if conflict is None:
            break
        key, slot = conflict
        if ban.late.pop(key, None) is None:
            ban.remove(ban.selected[key])
        ban.selected[key] = None
        ban.chance[key].update(state="dropped", slot=slot)
    for key, info in ban.chance.items():
        name = ban.selected.get(key)
        if info["state"] == "won":
            if name is None:
                info["state"] = "banned"  # the fix-up pass silenced it
            else:
                info["slot"] = block_slot(blocks[name])
    if not taken:
        return occupied
    if isinstance(occupied, dict):
        result = {slot: set(who) for slot, who in occupied.items()}
    else:
        result = {slot: {("", None)} for slot in occupied}  # a plain set counts for every block
    for slot, (key, name) in taken.items():
        result.setdefault(slot, set()).add((name, None))
        ban.chance[key]["takes"] = True
    return result


def _ban_call(ban, name, block, token, key):
    # A ~name / ~name.sub / ~name*slot call under the active bans. True = silenced (noted; a depth-0 call
    # whose bans the pre-scan added loses them). False = the call is used: its bans are added unless the
    # pre-scan already did. `key` = match start at the outermost level, else None.
    by = ban.covering(name, block)
    pre = key is not None and key in ban.pre_added
    if by:
        if pre:
            ban.remove(name)
            del ban.pre_added[key]
        ban.note("silenced", by, token=token)
        return True
    if not pre:
        ban.add(name, block)
    return False


def _top_pick(ban, key, category, blocks):
    # The depth-0 %category token at `key`: the block the selection / fix-up pass chose, or None when it
    # was silenced there or is banned now (a ban met while expanding the text to its left, or the bans
    # of a redrawn pick further left; then its own bans are dropped). A redrawn pick (ban.late) adds its
    # bans only here, so they apply to what is expanded after it.
    name = ban.selected[key]
    if name is None:
        return None
    late = ban.late.pop(key, None) is not None
    by = ban.covering(name, blocks[name])
    if by:
        if not late:
            ban.remove(name)
        ban.selected[key] = None
        ban.note("silenced", by, token=BLOCK_SYMBOL + name, via=CATEGORY_SYMBOL + category)
        return None
    if late:
        ban.add(name, blocks[name])
    return name


_CLEAN_BEFORE = re.compile(r"\s*,\s*" + re.escape(_SILENT))
_CLEAN_AFTER = re.compile(re.escape(_SILENT) + r"\s*,\s*")
_CLEAN_ALONE = re.compile(r"[ \t]*" + re.escape(_SILENT))
# An attention / editing group whose only content is silenced tokens (with whitespace / "," between them),
# optionally with a ":weight" part: "(x:1.2)", "( x )", "[x]", "[x:0.5]". A group the user wrote empty
# has no _SILENT inside and never matches.
_S = re.escape(_SILENT)
_NUM = r"(?::\s*[-+]?(?:\d+\.?\d*|\.\d+)\s*)?"
_EMPTY_GROUP = re.compile(r"\([\s,]*" + _S + r"(?:[\s,]*" + _S + r")*[\s,]*" + _NUM + r"\)"
                          r"|\[[\s,]*" + _S + r"(?:[\s,]*" + _S + r")*[\s,]*" + _NUM + r"\]")


# Section 43 (chance prompts and Pin only): a line that holds nothing but silenced tokens (and "," after
# them) goes with its line break, so "a,\n%C?30\nb" keeps the "," before it and leaves no blank line.
_CLEAN_LINE = re.compile(r"^[ \t]*" + _S + r"[ \t," + _S + r"]*\n(?=[\s" + _S + r"]*[^\s," + _S + r"])", re.M)
_CLEAN_LAST_LINE = re.compile(r"\s*,?\s*\n[ \t]*" + _S + r"[\s" + _S + r"]*\Z")


# Section 43 (same scope): a silenced token takes a "," with it only when it stands alone between separators:
# line / text start, "," or an opening bracket on its left; line / text end, ",", a closing bracket or a
# ":weight)" on its right.
_RUN = re.compile(_S + r"(?:[ \t]*" + _S + r")+")
_ALONE_RIGHT = re.compile(r"[ \t]*(?:\Z|[\n,)\]]|" + _NUM[:-1] + r"[)\]])")
_ALONE_LEFT = re.compile(r"(?:\A|[\n,(\[])[ \t]*\Z")
_COMMA_LEFT = re.compile(r"\s*,\s*\Z")
_COMMA_RIGHT = re.compile(r"\s*,\s*")


def _drop_silent(text):
    # Removes every silenced token: alone between separators -> with one neighbouring "," as in section
    # 38; next to words -> only the token and one neighbouring space (never one that keeps words apart).
    text = _RUN.sub(_SILENT, text)
    while True:
        before, found, after = text.partition(_SILENT)
        if not found:
            return text
        if _ALONE_LEFT.search(before) and _ALONE_RIGHT.match(after):
            comma = _COMMA_LEFT.search(before)
            if comma:
                before = before[:comma.start()]
            else:
                comma = _COMMA_RIGHT.match(after)
                if comma:
                    after = after[comma.end():]
                else:
                    before = before.rstrip(" \t")
        else:
            if before[-1:] in (" ", "\t") and (not after or after[0] in " \t\n,)]:|"):
                before = before[:-1]
            elif after[:1] in (" ", "\t") and (not before or before[-1] in " \t\n([:|"):
                after = after[1:]
        text = before + after


def _clean(text, lines=False):
    # Removes every silenced token of one expanded level with one neighbouring "," separator: the one
    # before it, else the one after it, else just the token. First, a bracket group left empty by
    # silenced tokens becomes one silenced token itself (repeated, so "((x))" goes as a whole). A level
    # that is left blank only keeps _SILENT, so the level above removes its separator too.
    # `lines` (section 43): whole silenced lines go first (_CLEAN_LINE), then _drop_silent()'s separator rule.
    if _SILENT not in text:
        return text
    t = text
    while True:
        collapsed = _EMPTY_GROUP.sub(_SILENT, t)
        if collapsed == t:
            break
        t = collapsed
    if lines:
        t = _drop_silent(_CLEAN_LAST_LINE.sub("", _CLEAN_LINE.sub("", t)))
        return t if t.strip() else _SILENT
    t = _CLEAN_ALONE.sub("", _CLEAN_AFTER.sub("", _CLEAN_BEFORE.sub("", t)))
    return t if t.strip() else _SILENT


REMOVED = _SILENT  # replacement for replace_tokens() callbacks; see clean_removed()


def clean_removed(text):
    """`text` without its REMOVED marks, each with one neighbouring separator (as a lost chance token)."""
    return _clean(text, lines=True).replace(_SILENT, "")


def _expand_with_bans(prompt, blocks, rng, depth, trace, occupied, added, picks, uses, forced, ban):
    # The ban path of expand() (section 38): pre-scan, selection pass, fix-up pass (redraws), then the
    # expansion of the whole prompt with the ban state passed down (bans of blocks met deeper are added
    # left to right).
    if depth > MAX_DEPTH:
        raise BlockCycleError("Block nesting too deep (possible cycle)")
    if occupied is None:
        occupied = slot_occupiers(prompt, blocks) if depth == 0 else set()
    ban.top = depth
    matches = list(_TOKEN.finditer(prompt))
    _prescan(matches, blocks, ban)
    _fix_up(_select(matches, blocks, rng, forced, ban, occupied), blocks, rng, forced, ban)
    if ban.chance:
        occupied = _settle_chance(matches, blocks, ban, occupied)
    out = _expand(prompt, blocks, rng, depth, trace, occupied, added, picks, uses=uses, forced=forced, ban=ban)
    return out.replace(_SILENT, "")


def _expand(prompt, blocks, rng, depth, trace, occupied, added, picks=None, uses=None, forced=None, ban=None):
    # `added`: names of blocks whose LoRA was already inserted in this top-level expand() call, or None
    # when LoRA insertion is off for the whole call.
    # `picks`: only the outermost call gets it (section 15); nested calls never pass it on.
    # `ban`: the bans.BanState of the ban path, None on the fast path (then no ban code runs at all).
    if depth > MAX_DEPTH:
        raise BlockCycleError("Block nesting too deep (possible cycle)")
    if occupied is None:
        occupied = slot_occupiers(prompt, blocks) if depth == 0 else set()

    def repl(match):
        symbol, name, sub = _parts(match)
        if symbol == BLOCK_SYMBOL:
            block = blocks.get(name)
            if not isinstance(block, dict):
                # Unknown name, or a broken non-dict entry in blocks.json: left untouched.
                return match.group(0)
            draw = _slot_part(match)
            if draw is not None:
                # Slot draw (section 10): one of the block's sub-blocks in that slot, whatever its
                # mode and the parent's active flag; 1 candidate -> no RNG. Only the drawn sub text
                # (+ the parent's LoRA) is inserted, and the drawn sub goes into the trace.
                candidates = slot_draw_candidates(block, draw)
                if not candidates:
                    return match.group(0)
                if ban is not None and _ban_call(ban, name, block, match.group(0), _top_key(ban, depth, match)):
                    if picks is not None:
                        picks.append({"kind": "slot", "name": name, "slot": draw, "sub": None, "silenced": True})
                    return _SILENT
                lora = _claim_lora(name, block, added)
                picked = candidates[0] if len(candidates) == 1 else rng.choice(candidates)
                if picks is not None:
                    picks.append({"kind": "slot", "name": name, "slot": draw, "sub": picked})
                if trace is not None:
                    trace.append((name, picked))
                _record_use(uses, name, "slot", depth, slot=draw, sub=picked)
                s = get_sub(block, picked)
                return _append_lora(_expand(s["text"], blocks, rng, depth + 1, trace, occupied, added,
                                            uses=uses, forced=forced, ban=ban), lora)
            if sub is not None:
                # Direct call: only the sub text (+ the parent's LoRA), whatever its mode and the
                # parent's active flag.
                s = get_sub(block, sub)
                if s is None:
                    return match.group(0)
                if ban is not None and _ban_call(ban, name, block, match.group(0), _top_key(ban, depth, match)):
                    return _SILENT
                lora = _claim_lora(name, block, added)
                _record_use(uses, name, "sub", depth, sub=sub)
                return _append_lora(_expand(s["text"], blocks, rng, depth + 1, trace, occupied, added,
                                            uses=uses, forced=forced, ban=ban), lora)
            if ban is not None and _ban_call(ban, name, block, match.group(0), _top_key(ban, depth, match)):
                return _SILENT
            _record_use(uses, name, "block", depth)
        else:
            pool = category_pool(blocks, name)  # active blocks only, sorted by name
            if not pool:
                return match.group(0)
            category = name
            if ban is not None:
                key = _top_key(ban, depth, match)
                lost = False
                if key is not None and key in ban.selected:
                    name = _top_pick(ban, key, category, blocks)  # chosen by the selection pass
                    if key in ban.chance:
                        lost = _note_chance(ban, key, name)
                elif not _chance_wins(_chance_part(match), category, blocks, rng, forced):
                    name, lost = None, True  # section 43, deeper texts
                else:
                    name = _ban_draw(ban, category, pool, blocks, rng, forced)
                    if name is not None:
                        ban.add(name, blocks[name])
                if name is None:
                    if picks is not None:
                        entry = {"kind": "category", "category": category, "block": None, "silenced": True}
                        picks.append({**entry, "chance_lost": True} if lost else entry)
                    return _SILENT
            else:
                fixed = forced.get(category) if isinstance(forced, dict) else None
                if isinstance(fixed, str) and isinstance(blocks.get(fixed), dict):
                    name = fixed  # section 31a: the pick this image's prompt already made, no RNG
                else:
                    name = _pick(pool, blocks, rng)
            block = blocks[name]
            if picks is not None:
                picks.append({"kind": "category", "category": category, "block": name})
            _record_use(uses, name, "category", depth, category=category)
        return _expand_block(name, block, blocks, rng, depth, trace, occupied, added, uses=uses,
                             forced=forced, ban=ban)

    result = _TOKEN.sub(repl, prompt)
    return result if ban is None else _clean(result, lines=ban.has_chance)


def _note_chance(ban, key, name):
    # The depth-0 chance token at `key` is reached with its final block `name` (None = silenced): one
    # chance event. Returns True when the token was lost or dropped (not silenced by a ban).
    info = ban.chance[key]
    state = "banned" if name is None and info["state"] == "won" else info["state"]
    if ban.chance_events is not None:
        ban.chance_events.append({"token": info["token"], "state": state, "block": name, "slot": info["slot"],
                                  "takes": info.get("takes", False)})
    return state in ("lost", "dropped")


def _top_key(ban, depth, match):
    # Key of a token of the outermost string of the ban path (its start offset), None for deeper texts.
    return match.start() if depth == ban.top else None


def replace_tokens(text, fn, with_chance=False):
    """Call fn(symbol, name, sub, slot) for every token of `text` (only the given string, no block
    texts), tokenised exactly like expand(): `sub` is set for ~name.sub, `slot` for ~name*slot (both
    None otherwise and for %Category). A str return value replaces the token (incl. a "?NN" part), None keeps
    it. `with_chance`: fn gets a fifth argument, NN of %Category?NN or None (section 43)."""
    def repl(m):
        symbol, name, sub = _parts(m)
        extra = (_chance_part(m),) if with_chance else ()
        new = fn(symbol, name, sub, _slot_part(m), *extra)
        return m.group(0) if new is None else new

    return _TOKEN.sub(repl, text)


def token_names(text):
    """(symbol, name) of every token of `text` (only the given string), in text order; the block name for
    ~name, ~name.sub and ~name*slot, the category for %Category."""
    return [_parts(m)[:2] for m in _TOKEN.finditer(text)]


def references(text, symbol, name):
    # True if text contains the exact token symbol+name (not just a prefix of a longer name).
    # ~name.sub and ~name*slot count as a reference to block name.
    return any(_parts(m)[:2] == (symbol, name) for m in _TOKEN.finditer(text))


def sub_references(text, parent, sub):
    # True if text contains the exact token ~parent.sub (a ~parent*slot draw is not one).
    return any(_parts(m) == (BLOCK_SYMBOL, parent, sub) for m in _TOKEN.finditer(text))


def rename_token(text, symbol, old, new):
    # symbol+old -> symbol+new; for blocks also ~old.sub -> ~new.sub and ~old*slot -> ~new*slot;
    # %old?NN -> %new?NN.
    def repl(m):
        sym, name, sub = _parts(m)
        if sym == symbol and name == old:
            draw = _slot_part(m)
            if draw is not None:
                return symbol + new + SLOT_DRAW_SEPARATOR + draw
            if m.group(7):
                return symbol + new + CHANCE_SEPARATOR + m.group(7)
            return symbol + new + (SUB_SEPARATOR + sub if sub is not None else "")
        return m.group(0)

    return _TOKEN.sub(repl, text)


def rename_sub_tokens(text, parent, mapping):
    # Rename sub-block references: ~parent.old -> ~parent.mapping[old] for every key in mapping, all in
    # one pass (so swaps like {"a": "b", "b": "a"} work). ~parent*slot draw tokens, other blocks' tokens
    # and %Category tokens are left unchanged.
    def repl(m):
        sym, name, sub = _parts(m)
        if sym == BLOCK_SYMBOL and name == parent and sub in mapping:
            return BLOCK_SYMBOL + parent + SUB_SEPARATOR + mapping[sub]
        return m.group(0)

    return _TOKEN.sub(repl, text)


def find_unknown(expanded):
    # expand() leaves unknown names untouched, so any token still present
    # in the expanded text is a name that was not found at any depth. A "?NN" part (section 43) is not
    # part of the reported name.
    seen = []
    for m in _TOKEN.finditer(expanded):
        token = CATEGORY_SYMBOL + m.group(6) if m.group(7) else m.group(0)
        if token not in seen:
            seen.append(token)
    return seen


def find_all_inactive(expanded, blocks):
    # Category names whose %Category token is still in the expanded text because the category
    # has blocks but all of them are inactive. A category with no blocks at all is not listed
    # here (it stays "unknown"). Works on the expanded text, so nested tokens are found too.
    result = []
    for m in _TOKEN.finditer(expanded):
        symbol, cat, _ = _parts(m)
        if symbol != CATEGORY_SYMBOL or cat in result:
            continue
        members = [b for b in blocks.values() if in_category(b, cat)]
        if members and not any(is_active(b) for b in members):
            result.append(cat)
    return result


def _without_loras(expanded, blocks):
    # The expanded text with every token-looking block LoRA text (section 9) blanked out, so a literal
    # LoRA text such as "<lora:x~y:1>" is not reported as an unknown block / category. Longest first, so
    # a LoRA text that contains another one is removed as a whole. Replaced by a space (not ""), so the
    # text around it cannot merge into a new token.
    loras = {block_lora(b) for b in blocks.values()}
    loras = sorted((t for t in loras if t is not None and _TOKEN.search(t)), key=len, reverse=True)
    for t in loras:
        expanded = expanded.replace(t, " ")
    return expanded


def preview_warnings(expanded, blocks):
    # (unknown, all_inactive) for the preview panel; all-inactive %Category tokens are not
    # also listed as unknown. Tokens that only occur inside a block's literal LoRA text are ignored.
    expanded = _without_loras(expanded, blocks)
    all_inactive = find_all_inactive(expanded, blocks)
    skip = {CATEGORY_SYMBOL + c for c in all_inactive}
    unknown = [u for u in find_unknown(expanded) if u not in skip]
    return unknown, all_inactive
