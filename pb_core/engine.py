"""Randomness engine v2 for ONE scope (design notes section 54, step 2a). Pure Python, no WebUI imports.

Every runtime expansion goes through this module (called via pb_core/expansion.py, which decides the key
scopes; steps 3b / 3c). The old v1 engine (parser.expand) was removed in step 3d. expand() is ONE scope (one line).
expand_lines() (step 2b, bottom of this module) adds Forge Couple lines: 54.6 lines / regions / structural
blocks and 54.7 separator / marker translation; see its docstring for breaks, line count, scopes, keys and
the returned structure.

Every decision is keyed (pb_core/rng.py, "PromptBlocks rng: 2"); there is no random.Random stream, so a
decision never depends on how many other decisions came before it.

KEY GRAMMAR (part of the rng: 2 contract; every key is "/"-joined, see rng.key)

    scope prefix    S = the scope parts joined with "/"             e.g. "pos/main"
                    (expand(scope=parts), default ("pos", "main"); domain= / region= are the short form
                    scope=(domain, region)). Runtime scopes are decided in pb_core/expansion.py, e.g.
                    "pos/main", "neg/main", "ad/all/{block}/tab{t}", "ad/r{k}/{block}/tab{t}".
    Every text (the prompt, a block text, a sub-block text) has a prefix T; the prompt's T is S.
    Tokens of a text with prefix T:
      %Cat?NN roll          T/chance/{Cat}#{occ}
      %Cat / %Cat?NN rank   T/pick/{Cat}#{occ}        rank_weighted over the active pool, block weights
      ~name*slot draw       T/slotdraw/{name}*{slot}#{occ}   pick_weighted, equal weights
    Expansion keys (E) of a use, whatever token produced it:
      block-level use of X  E = T/block/{X}#{use_occ}      (~X, %Cat -> X, %Cat?NN -> X)
      sub use of X.S        E = T/sub/{X}.{S}#{use_occ}    (~X.S, ~X*slot -> S)
    Inside a block-level use E of X:
      E/sub_roll/{S}        roll of the Random sub-block S (its chance, default 50)
      E/sub_slot/{SL}       Rule 2: pick_weighted (equal weights) among the slot SL candidates
      E/text                prefix T of X's own text
      E/subtext/{S}         prefix T of the automatic sub-block S's text
    Inside a sub use E:     E/text is the prefix T of that sub-block's text.

    occ counting (per text, i.e. per prefix T, in text order of that text only):
      %Cat and %Cat?NN of the same category share one counter; every such token counts, whatever happens
      to it (unknown / empty-pool tokens and malformed chance tokens such as %Cat?05, which stay in the
      text untouched, are not tokens of the engine and do not count; %Cat?0 is a valid token, always lost).
      ~name*slot: one counter per (name, slot).
    use_occ counting (per text, text order): one counter per "block/{X}" and per "sub/{X}.{S}". A token
    counts when it HAS a choice: an explicit call always (also when a ban silences it), a %Cat token
    while its rank cursor points at a block (also when a ban cycle silences it), a slot draw with its
    drawn sub. A lost / slot-dropped %Cat?NN and an exhausted %Cat (every candidate banned) do not
    count. Counting looks at choices only, never at ban labels, so keys never depend on the ban solve.
    => Pin invariance: "%PChar" -> "~saber" keeps T/block/saber#k, so every nested choice is identical.

SOLVER (one scope)
  Nodes: every token of the prompt and, once a node is opened, of the texts it inserts (own text, slot-less
  automatic subs, later the chosen slotted subs). A node's identity is (prefix of its text, token index).
  Persistent state: rank cursors per %Cat node (only ever advance), opened set, Tier-2 dropped set.
  Round = rebuild the tree from that state, label it, then:
    1. open every ALIVE node not opened yet (children appear UNDECIDED) -> next round;
    2. else advance the cursor of every DEAD %Cat node whose pick an ALIVE banner (or an image ban)
       covers, to the next rank entry not covered and not ancestor-incompatible (none -> silenced) ->
       next round;
    3. else (stage 0) Tier-2 slot step: tier-1 slots = given `occupied` + slots of ALIVE Tier-1 nodes;
       ALIVE Tier-2 nodes left to right: slot taken -> dropped for good, cursors and opened set reset,
       start again; else the slot is taken.
  Labeling (grounded, from scratch each round): attack u -> v when u != v, cur(u) != cur(v) and the bans
  of cur(u) cover cur(v) (by ~name or its category) or v is %C and u bans %C. Image bans (`bans=`) are
  always-alive banners. Repeat: a node whose parent is DEAD / GONE -> GONE; attacked by ALIVE -> DEAD;
  no attacker left (all DEAD / GONE) and parent ALIVE (or a prompt token) -> ALIVE. Stuck (cycle):
  the leftmost UNDECIDED node whose parent is ALIVE wins (ALIVE), its undecided targets and attackers die.
  Ancestor immunity: a candidate whose bans cover one of its ancestors' blocks is ancestor-incompatible
  (a %Cat skips it, an explicit call is silenced), so a nested token can never kill its own ancestors.
  Slots: Tier 1 = ~x, ~x.sub, ~x*slot, %Cat (any depth); Tier 2 = %Cat?NN (any depth); only stage-0
  survivors occupy. Tier 3 = automatic sub-blocks: slot-less ones are decided at build time (their roll
  is keyed) and take part in the solve; slotted ones are chosen after stage 0 from the final occupied map
  (own-slot exception, Rule 2), and their texts are solved in later stages ("late"): they see every
  earlier ban, can be silenced, but never silence / occupy anything of an earlier stage.
  Termination: opened set, cursors and dropped set only grow (until a Tier-2 drop resets the first two),
  all bounded by the finite tree (MAX_DEPTH), so the number of rounds is finite.
  Known residuals (rare, need ban cycles or banners that die after causing a redraw): a cursor never moves
  back, so a %Cat can keep a redraw caused by a banner that died later (no ban event is reported for it);
  with ban cycles the leftmost-wins result can depend on whether a token is %Cat or ~x, so Pin invariance
  is only guaranteed for cycle-free ban graphs (measured: 0 / 3000 on the test block set, about 5 / 3000 on
  dense random cyclic ban graphs).
"""

import re

from . import regions, rng
from .bans import block_bans, covers, normalize_initial, reaches_chance
from .lora import block_lora
from .parser import (BLOCK_SYMBOL, CATEGORY_SYMBOL, MAX_DEPTH, SLOT_DRAW_SEPARATOR, SUB_JOINER, _SILENT, _TOKEN,
                     BlockCycleError, _append_lora, _chance_part, _clean, _malformed, _parts, _slot_part,
                     slot_draw_candidates)
from .subs import block_slot, get_sub, normalize_subs, sub_chance
from .weights import block_weight, category_pool

UNDEC, ALIVE, DEAD, GONE = 0, 1, 2, 3
_ROUND_LIMIT = 100000  # defensive only; the solve is finite by construction


class _Node:
    __slots__ = ("id", "kind", "token", "depth", "order", "parent", "ancestors", "stage", "name", "sub", "slot",
                 "chance", "tier", "status", "cur", "drawn", "cands", "cursor", "forced", "exp", "sections",
                 "overflow", "anc_block", "skipped_anc", "line", "lines", "skel")

    def __init__(self):
        self.kind = "raw"
        self.status = None
        self.cur = None
        self.sub = None
        self.slot = None
        self.chance = None
        self.tier = 1
        self.drawn = None
        self.cands = None
        self.cursor = None
        self.forced = False
        self.exp = None
        self.sections = None
        self.overflow = False
        self.anc_block = None
        self.skipped_anc = None
        self.line = None    # expand_lines: final line of the token (None in the one-scope engine)
        self.lines = None   # expand_lines: lines a structural (skeleton) node spans
        self.skel = False   # expand_lines: frozen structural node (always ALIVE, never re-decided)


class _Section:
    __slots__ = ("text", "matches", "nodes")

    def __init__(self, text, matches, nodes):
        self.text, self.matches, self.nodes = text, matches, nodes


class _Solver:
    def __init__(self, prompt, blocks, seed, prefix, forced, apply_bans, nested_chance, image_bans, occupied,
                 cache=None):
        self.prompt = prompt
        self.blocks = blocks
        self.seed = seed
        self.prefix = prefix
        self.forced = forced if isinstance(forced, dict) else {}
        self.apply_bans = apply_bans
        self.nested_chance = nested_chance
        self.image = list(image_bans.items()) if apply_bans else []
        self.init_occ = {}
        if isinstance(occupied, dict):
            for slot, who in occupied.items():
                self.init_occ[slot] = set(who) if isinstance(who, (set, frozenset, list, tuple)) else {("", None)}
        elif occupied:
            for slot in occupied:
                self.init_occ[slot] = {("", None)}
        self.cursors = {}
        self.dropped = {}   # node id -> slot it was dropped for
        self.opened = set()
        self.slotted = {}   # (node id, exp) -> (stage, frozenset of chosen slotted sub names)
        self.frozen = {}    # node id -> (label, cycle winner node id or None)
        self.occupiers = {}  # survivors only (stage 0)
        self._ranks = {}
        self._matches = {}
        self._bans = {}
        # Category pools may be shared by several calls over the same unchanged blocks (expand(cache=)).
        self._pools = cache.setdefault("pools", {}) if isinstance(cache, dict) else {}
        self._subs = {}
        self.decisions = {}  # keys of seed-dependent decisions made during the solve (ordered set, see expand)

    # ---- small helpers ----

    def decide(self, key):
        """Record that the keyed draw `key` could have come out differently with another seed."""
        self.decisions[key] = None

    def bans_of(self, name):
        found = self._bans.get(name)
        if found is None:
            found = self._bans[name] = block_bans(self.blocks.get(name)) if self.apply_bans else []
        return found

    def pool(self, category):
        """weights.category_pool, memoized for this solve (every round rebuilds the tree; the blocks never
        change during one call)."""
        found = self._pools.get(category)
        if found is None:
            found = self._pools[category] = category_pool(self.blocks, category)
        return found

    def subs_of(self, name):
        """normalize_subs of block `name`, memoized for this solve (read only: never modify the list)."""
        found = self._subs.get(name)
        if found is None:
            found = self._subs[name] = normalize_subs(self.blocks[name])
        return found

    def sub_of(self, name, sub):
        """subs.get_sub(blocks[name], sub) through the memo: the normalised sub-block dict or None."""
        for s in self.subs_of(name):
            if s["name"] == sub:
                return s
        return None

    def matches(self, text):
        found = self._matches.get(text)
        if found is None:
            found = self._matches[text] = list(_TOKEN.finditer(text))
        return found

    def ranked(self, key, pool):
        found = self._ranks.get(key)
        if found is None:
            found = self._ranks[key] = rng.rank_weighted(self.seed, key,
                                                         [(n, block_weight(self.blocks[n])) for n in pool])
        return found

    def roll(self, key, percent):
        """rng.roll, recording the decision when the percent leaves the outcome open (0 < percent < 100)."""
        if isinstance(percent, (int, float)) and not isinstance(percent, bool) and 0 < percent < 100:
            self.decide(key)
        return rng.roll(self.seed, key, percent)

    def fixed(self, category):
        f = self.forced.get(category)
        return f if isinstance(f, str) and isinstance(self.blocks.get(f), dict) else None

    def incompatible(self, cand, ancestors, node=None):
        """Name of the first ancestor block that `cand`'s bans cover (ancestor immunity), else None.
        `node`: the node `cand` is a candidate of (hook for the line solver; unused here)."""
        if not self.apply_bans:
            return None
        bans = self.bans_of(cand)
        if not bans:
            return None
        for a in ancestors:
            if a.cur != cand and covers(bans, a.cur, self.blocks[a.cur]):
                return a.cur
        return None

    def bans_cover(self, bans, banner, v, cand):
        """True when `bans` (of block `banner`) covers candidate block `cand` of node v."""
        if banner == cand:
            return False
        return covers(bans, cand, self.blocks[cand]) or (v.kind == "cat" and CATEGORY_SYMBOL + v.name in bans)

    # ---- tree ----

    def build(self):
        self.nodes = []
        return self.section(self.prompt, self.prefix, 0, None, (), 0, ())

    def section(self, text, prefix, depth, parent, order, stage, ancestors):
        matches = self.matches(text)
        nodes = []
        cat_occ, draw_occ, use_occ = {}, {}, {}
        for idx, m in enumerate(matches):
            n = self.make(m, prefix, idx, depth, parent, order + (idx,), stage, ancestors, cat_occ, draw_occ)
            nodes.append(n)
            if n.kind == "raw":
                continue
            self.nodes.append(n)
            if n.cur is None:
                continue
            ukey = (f"sub/{n.cur}.{n.drawn if n.kind == 'draw' else n.sub}" if n.kind in ("sub", "draw")
                    else f"block/{n.cur}")
            k = use_occ.get(ukey, 0)
            use_occ[ukey] = k + 1
            n.exp = f"{prefix}/{ukey}#{k}"
            if n.status is None and (n.id, n.exp) in self.opened:
                if depth + 1 > MAX_DEPTH:
                    n.overflow = True
                else:
                    n.sections = self.children(n)
        return _Section(text, matches, nodes)

    def make(self, m, prefix, idx, depth, parent, order, stage, ancestors, cat_occ, draw_occ):
        n = _Node()
        n.id = (prefix, idx)
        n.token = m.group(0)
        n.depth, n.order, n.parent, n.ancestors, n.stage = depth, order, parent, ancestors, stage
        symbol, name, sub = _parts(m)
        n.name = name
        blocks = self.blocks
        if symbol == BLOCK_SYMBOL:
            block = blocks.get(name)
            if not isinstance(block, dict):
                return n
            draw = _slot_part(m)
            if draw is not None:
                cands = slot_draw_candidates(block, draw)
                if not cands:
                    return n
                k = draw_occ.get((name, draw), 0)
                draw_occ[(name, draw)] = k + 1
                n.kind, n.slot = "draw", draw
                if len(cands) == 1:
                    n.drawn = cands[0]
                else:
                    dkey = f"{prefix}/slotdraw/{name}{SLOT_DRAW_SEPARATOR}{draw}#{k}"
                    self.decide(dkey)
                    n.drawn = rng.pick_weighted(self.seed, dkey, [(c, 1) for c in cands])
            elif sub is not None:
                if self.sub_of(name, sub) is None:
                    return n
                n.kind, n.sub = "sub", sub
            else:
                n.kind = "block"
            n.cur = name
            anc = self.incompatible(name, ancestors, n)
            if anc is not None:
                n.status, n.anc_block = "ancestor", anc
            return n
        if _malformed(m):
            return n  # malformed %Cat?05 etc. (design notes 54.3 / O8): left as is, like an unknown name
        pool = self.pool(name)
        if not pool:
            return n
        k = cat_occ.get(name, 0)
        cat_occ[name] = k + 1
        n.kind = "cat"
        fixed = self.fixed(name)
        chance = _chance_part(m)
        if self.apply_bans and chance is not None:
            n.chance = chance
            n.tier = 0 if (self.nested_chance or stage > 0) else 2
            if fixed is None and not self.roll(f"{prefix}/chance/{name}#{k}", chance):
                n.status = "lost"
                return n
            if n.id in self.dropped:
                n.status = "dropped"
                return n
        if fixed is not None:
            n.cands, n.forced = [fixed], True
        else:
            rkey = f"{prefix}/pick/{name}#{k}"
            n.cands = self.ranked(rkey, pool)
            if len(n.cands) > 1:
                self.decide(rkey)
        cursor = self.cursors.get(n.id)
        if cursor is None:
            cursor = 0
            skipped = []
            while cursor < len(n.cands):
                anc = self.incompatible(n.cands[cursor], ancestors, n)
                if anc is None:
                    break
                skipped.append((n.cands[cursor], anc))
                cursor += 1
            self.cursors[n.id] = cursor
            if skipped:
                self.cursors[(n.id, "anc")] = skipped
        n.cursor = cursor
        n.skipped_anc = self.cursors.get((n.id, "anc"))
        if cursor >= len(n.cands):
            n.status = "exhausted"
        else:
            n.cur = n.cands[cursor]
        return n

    def children(self, n):
        blocks = self.blocks
        E = n.exp
        anc = n.ancestors + (n,)
        if n.kind in ("sub", "draw"):
            s = self.sub_of(n.cur, n.drawn if n.kind == "draw" else n.sub)
            return [(0, None, self.section(s["text"], E + "/text", n.depth + 1, n, n.order + (0,), n.stage, anc))]
        block = blocks[n.cur]
        own = block.get("text")
        secs = [(0, None, self.section(own if isinstance(own, str) else "", E + "/text", n.depth + 1, n,
                                       n.order + (0,), n.stage, anc))]
        chosen = self.slotted.get((n.id, E))
        for i, s in enumerate(self.subs_of(n.cur)):
            if s["slot"] is None:
                if s["mode"] == "exclude":
                    continue
                if s["mode"] == "random" and not self.roll(f"{E}/sub_roll/{s['name']}", sub_chance(s)):
                    continue
                stage = n.stage
            else:
                if chosen is None or s["name"] not in chosen[1]:
                    continue
                stage = chosen[0]
            secs.append((i + 1, s["name"], self.section(s["text"], f"{E}/subtext/{s['name']}", n.depth + 1, n,
                                                        n.order + (i + 1,), stage, anc)))
        return secs

    def node_slot(self, n):
        if n.kind == "sub":
            return self.sub_of(n.cur, n.sub)["slot"]
        if n.kind == "draw":
            return n.slot
        return block_slot(self.blocks[n.cur])

    def occupier(self, n):
        if n.kind == "sub":
            return (n.cur, n.sub)
        if n.kind == "draw":
            return (n.cur, SLOT_DRAW_SEPARATOR + n.slot)
        return (n.cur, None)

    # ---- labeling ----

    def label(self, stage):
        parts = [n for n in self.nodes if n.status is None]
        lab, winner, fixed = {}, {}, set()
        for n in parts:
            if n.skel:
                lab[n.id] = ALIVE
                fixed.add(n.id)
            elif n.stage < stage:
                lab[n.id], w = self.frozen[n.id]
                if w is not None:
                    winner[n.id] = w
                fixed.add(n.id)
            else:
                lab[n.id] = UNDEC
        att_in = {n.id: [] for n in parts}
        att_out = {n.id: [] for n in parts}
        image_hit = {}
        if self.apply_bans:
            # Edges into frozen nodes are kept for the reports; they never change a frozen label. A node of
            # a later stage (inside a slotted sub-block) never attacks a node of an earlier stage.
            banners = [u for u in parts if self.bans_of(u.cur)]
            for v in parts:
                for u in banners:
                    if u is v or u.stage > v.stage or v in u.ancestors or not self.can_attack(u, v):
                        continue
                    if self.bans_cover(self.bans_of(u.cur), u.cur, v, v.cur):
                        att_in[v.id].append(u)
                        att_out[u.id].append(v)
                hit = [b for b, bans in self.image if self.bans_cover(bans, b, v, v.cur)]
                if hit:
                    image_hit[v.id] = hit
                    if v.id not in fixed:
                        lab[v.id] = DEAD
        while True:
            changed = False
            for v in parts:
                if lab[v.id] != UNDEC:
                    continue
                p = v.parent
                if p is not None and lab[p.id] in (DEAD, GONE):
                    lab[v.id] = GONE
                    changed = True
                    continue
                live = [u for u in att_in[v.id] if lab[u.id] not in (DEAD, GONE)]
                if any(lab[u.id] == ALIVE for u in live):
                    lab[v.id] = DEAD
                    changed = True
                elif not live and (p is None or lab[p.id] == ALIVE):
                    lab[v.id] = ALIVE
                    changed = True
            if changed:
                continue
            w = next((v for v in parts if lab[v.id] == UNDEC and (v.parent is None or lab[v.parent.id] == ALIVE)),
                     None)
            if w is None:
                break
            lab[w.id] = ALIVE
            for v in att_out[w.id]:
                if lab[v.id] == UNDEC:
                    lab[v.id] = DEAD
            for u in att_in[w.id]:
                if lab[u.id] == UNDEC:
                    lab[u.id] = DEAD
                    winner[u.id] = w.id
        self.parts, self.lab, self.winner = parts, lab, winner
        self.att_in, self.image_hit = att_in, image_hit
        self.by_id = {n.id: n for n in parts}

    def can_attack(self, u, v):
        """Scope hook: True when node u's bans may reach node v (always, in one scope)."""
        return True

    def alive_banners(self):
        return [(u, self.bans_of(u.cur)) for u in self.parts if self.lab[u.id] == ALIVE and self.bans_of(u.cur)]

    def covering(self, v, cand, alive):
        """Block names of the ALIVE banners and image banners that cover candidate `cand` of node v (never
        v's own descendants)."""
        found = []
        for u, bans in alive:
            if u is v or u.stage > v.stage or v in u.ancestors or not self.can_attack(u, v):
                continue
            if self.bans_cover(bans, u.cur, v, cand) and u.cur not in found:
                found.append(u.cur)
        for b, bans in self.image:
            if self.bans_cover(bans, b, v, cand) and b not in found:
                found.append(b)
        return found

    # ---- round steps ----

    def open_alive(self, stage):
        new = False
        for n in self.parts:
            if (n.stage == stage and self.lab[n.id] == ALIVE and n.sections is None and not n.overflow
                    and (n.id, n.exp) not in self.opened):
                self.opened.add((n.id, n.exp))
                new = True
        return new

    def advance(self, stage):
        alive = self.alive_banners()
        moved = False
        for v in self.parts:
            if v.stage != stage or v.kind != "cat" or self.lab[v.id] != DEAD:
                continue
            if not self.covering(v, v.cur, alive):
                continue  # lost a ban cycle: nobody alive bans its pick, it stays as it is
            j = v.cursor + 1
            skipped = list(self.cursors.get((v.id, "anc")) or [])
            while j < len(v.cands):
                c = v.cands[j]
                if not self.covering(v, c, alive):
                    anc = self.incompatible(c, v.ancestors, v)
                    if anc is None:
                        break
                    skipped.append((c, anc))
                j += 1
            self.cursors[v.id] = j
            if skipped:
                self.cursors[(v.id, "anc")] = skipped
            moved = True
        return moved

    def tier2(self):
        taken = set(self.init_occ)
        for n in self.parts:
            if n.stage == 0 and n.tier == 1 and self.lab[n.id] == ALIVE:
                slot = self.node_slot(n)
                if slot is not None:
                    taken.add(slot)
        drops = {}
        for n in self.parts:
            if n.stage == 0 and n.tier == 2 and self.lab[n.id] == ALIVE:
                slot = block_slot(self.blocks[n.cur])
                if slot is None:
                    continue
                if slot in taken:
                    drops[n.id] = slot
                else:
                    taken.add(slot)
        if not drops:
            return False
        self.dropped.update(drops)
        self.cursors.clear()
        self.opened.clear()
        return True

    def final_occupiers(self):
        occ = {}
        for n in self.parts:
            if n.stage == 0 and n.tier in (1, 2) and self.lab[n.id] == ALIVE:
                slot = self.node_slot(n)
                if slot is not None:
                    occ.setdefault(slot, set()).add(self.occupier(n))
        return occ

    def occupied_for(self, name, n=None):
        own = (name, None)
        result = set()
        for occ in (self.init_occ, self.occupiers):
            for slot, who in occ.items():
                if any(o != own for o in who):
                    result.add(slot)
        return result

    def select_slotted(self, stage):
        made = False
        for n in self.parts:
            if self.lab[n.id] != ALIVE or n.kind not in ("block", "cat") or (n.id, n.exp) in self.slotted:
                continue
            subs = [s for s in self.subs_of(n.cur) if s["slot"] is not None]
            if not subs:
                continue
            busy = self.occupied_for(n.cur, n)
            pools = {}
            for s in subs:
                pool = pools.setdefault(s["slot"], [])
                if s["slot"] in busy or s["mode"] == "exclude" or not self.slot_pool_ok(s):
                    continue
                if s["mode"] == "random" and not self.roll(f"{n.exp}/sub_roll/{s['name']}", sub_chance(s)):
                    continue
                pool.append(s["name"])
            chosen = set()
            for slot, pool in pools.items():
                if len(pool) == 1:
                    chosen.add(pool[0])
                elif pool:
                    skey = f"{n.exp}/sub_slot/{slot}"
                    self.decide(skey)
                    chosen.add(rng.pick_weighted(self.seed, skey, [(p, 1) for p in pool]))
            self.slotted[(n.id, n.exp)] = (stage + 1, frozenset(chosen))
            made = made or bool(chosen)
        return made

    def slot_pool_ok(self, s):
        """Hook: False to keep the slotted sub-block `s` out of Rule 2's pool (line solver)."""
        return True

    def pending_stage(self, stage):
        """Hook: True when nodes of a later stage exist without a new slotted choice (line solver)."""
        return False

    def run(self):
        stage = 0
        rounds = 0
        while True:
            while True:
                rounds += 1
                if rounds > _ROUND_LIMIT:
                    raise BlockCycleError("Block bans could not be resolved")
                self.root = self.build()
                self.label(stage)
                if self.open_alive(stage) or self.advance(stage):
                    continue
                if stage == 0 and self.tier2():
                    continue
                break
            for n in self.parts:
                if n.stage == stage:
                    w = self.winner.get(n.id)
                    self.frozen[n.id] = (self.lab[n.id], w)
            if stage == 0:
                self.occupiers = self.final_occupiers()
            if not self.select_slotted(stage) and not self.pending_stage(stage):
                break
            stage += 1
        self.root = self.build()
        self.label(stage + 1)  # every node frozen: final labels


class _Renderer:
    def __init__(self, solver, lora, trace, picks, uses, ban_events, chance_events, marker=None):
        self.s = solver
        self.added = set() if lora else None
        self.trace, self.picks, self.uses = trace, picks, uses
        self.ban_events, self.chance_events = ban_events, chance_events
        self.alive = solver.alive_banners()
        self._lines = None
        self.marker_re = _marker_re(marker) if marker else None
        self._marks = {}

    def marks(self, sec):
        """Spans of the marker word in a BLOCK text section (never the prompt itself), outside its tokens."""
        if self.marker_re is None or sec is self.s.root:
            return ()
        found = self._marks.get(sec.text)
        if found is None:
            found = self._marks[sec.text] = tuple(
                b.span() for b in self.marker_re.finditer(sec.text)
                if not any(m.start() < b.end() and b.start() < m.end() for m in sec.matches))
        return found

    def plain(self, sec, a, b, marks):
        """sec.text[a:b] (plain text between tokens) with every marker span inside written as a new line."""
        if not marks:
            return sec.text[a:b]
        out = []
        for s, e in marks:
            if a <= s and e <= b:
                out.append(sec.text[a:s])
                out.append("\n")
                a = e
        out.append(sec.text[a:b])
        return "".join(out)

    def lines(self):
        if self._lines is None:
            self._lines = reaches_chance(self.s.prompt, self.s.blocks)
        return self._lines

    def event(self, kind, by, **details):
        if self.ban_events is not None:
            names = []
            for b in by:
                if b not in names:
                    names.append(b)
            self.ban_events.append({"kind": kind, "by": names, **details})

    def claim(self, name):
        if self.added is None:
            return None
        lora = block_lora(self.s.blocks[name])
        if lora is None or name in self.added:
            return None
        self.added.add(name)
        return lora

    def use(self, name, via, depth, **extra):
        if self.uses is not None:
            self.uses.append({"block": name, "via": via, "depth": depth, **extra})

    def section(self, sec):
        out, pos = [], 0
        marks = self.marks(sec)
        for m, n in zip(sec.matches, sec.nodes):
            out.append(self.plain(sec, pos, m.start(), marks))
            out.append(self.node(n))
            pos = m.end()
        out.append(self.plain(sec, pos, len(sec.text), marks))
        text = "".join(out)
        return _clean(text, lines=self.lines()) if _SILENT in text else text

    # ---- ban / chance reports (final state only) ----

    def kept_out_events(self, v):
        # A %Cat node that has a pick: one event per rank entry it skipped, truthful only (see covering).
        for c, anc in v.skipped_anc or []:
            self.event("kept_out", [c], block=c, category=v.name, ancestor=anc)
        anc_names = {c for c, _ in v.skipped_anc or []}
        for c in v.cands[:v.cursor]:
            if c in anc_names:
                continue
            by = self.s.covering(v, c, self.alive)
            if by:  # a candidate skipped only because of a banner that did not survive is not reported
                self.event("kept_out", by, block=c, category=v.name)

    def silenced_events(self, n):
        s = self.s
        if n.status == "ancestor":
            self.event("silenced", [n.cur], token=n.token, ancestor=n.anc_block)
            return
        if n.status == "exhausted":
            if n.skipped_anc:
                for c, anc in n.skipped_anc:
                    self.event("kept_out", [c], block=c, category=n.name, ancestor=anc)
            whole = [u.cur for u, bans in self.alive
                     if CATEGORY_SYMBOL + n.name in bans and n not in u.ancestors and s.can_attack(u, n)]
            whole += [b for b, bans in s.image if CATEGORY_SYMBOL + n.name in bans]
            if whole:
                self.event("silenced", whole, token=CATEGORY_SYMBOL + n.name)
            elif n.forced:
                self.event("silenced", s.covering(n, n.cands[0], self.alive), token=BLOCK_SYMBOL + n.cands[0],
                           via=CATEGORY_SYMBOL + n.name)
            else:
                by = []
                anc_names = {c for c, _ in n.skipped_anc or []}
                for c in n.cands:
                    if c not in anc_names:
                        by += s.covering(n, c, self.alive)
                self.event("silenced", by, token=CATEGORY_SYMBOL + n.name, empty=True)
            return
        if n.status is not None:
            return  # lost / dropped chance token: no ban event
        by = [u.cur for u in s.att_in[n.id] if s.lab[u.id] == ALIVE] + s.image_hit.get(n.id, [])
        details = {"token": n.token} if n.kind != "cat" else {"token": BLOCK_SYMBOL + n.cur,
                                                               "via": CATEGORY_SYMBOL + n.name}
        if by:
            self.event("silenced", by, **details)
        else:
            w = s.winner.get(n.id)
            self.event("silenced", [s.by_id[w].cur] if w in s.by_id else [], cycle=True, **details)

    def chance_event(self, n, state, block=None, slot=None, takes=False):
        if self.chance_events is not None:
            self.chance_events.append({"token": n.token, "state": state, "block": block, "slot": slot,
                                       "takes": takes})

    # ---- nodes ----

    def node(self, n):
        s = self.s
        if n.kind == "raw":
            return n.token
        top = n.depth == 0
        report_chance = top and n.kind == "cat" and n.tier == 2
        alive = n.status is None and s.lab.get(n.id) == ALIVE
        if not alive:
            if n.kind == "cat" and n.status is None:
                self.kept_out_events(n)
            self.silenced_events(n)
            if top and self.picks is not None:
                if n.kind == "cat":
                    entry = {"kind": "category", "category": n.name, "block": None, "silenced": True}
                    if n.status in ("lost", "dropped"):
                        entry["chance_lost"] = True
                    self.picks.append(entry)
                elif n.kind == "draw":
                    self.picks.append({"kind": "slot", "name": n.cur, "slot": n.slot, "sub": None, "silenced": True})
            if report_chance:
                if n.status == "lost":
                    self.chance_event(n, "lost")
                elif n.status == "dropped":
                    self.chance_event(n, "dropped", slot=s.dropped.get(n.id))
                else:
                    self.chance_event(n, "banned")
            return _SILENT
        if n.overflow:
            raise BlockCycleError("Block nesting too deep (possible cycle)")
        blocks = s.blocks
        if n.kind == "draw":
            lora = self.claim(n.cur)
            if top and self.picks is not None:
                self.picks.append({"kind": "slot", "name": n.cur, "slot": n.slot, "sub": n.drawn})
            if self.trace is not None:
                self.trace.append((n.cur, n.drawn))
            self.use(n.cur, "slot", n.depth, slot=n.slot, sub=n.drawn)
            return self.combine([self.section(n.sections[0][2])], lora)
        if n.kind == "sub":
            lora = self.claim(n.cur)
            self.use(n.cur, "sub", n.depth, sub=n.sub)
            return self.combine([self.section(n.sections[0][2])], lora)
        if n.kind == "cat":
            self.kept_out_events(n)
            if top and self.picks is not None:
                self.picks.append({"kind": "category", "category": n.name, "block": n.cur})
            if report_chance:
                slot = block_slot(blocks[n.cur])
                self.chance_event(n, "won", block=n.cur, slot=slot, takes=slot is not None)
            self.use(n.cur, "category", n.depth, category=n.name)
        else:
            self.use(n.cur, "block", n.depth)
        lora = self.claim(n.cur)
        parts = [self.section(n.sections[0][2])]
        for _, sub, sec in n.sections[1:]:
            if self.trace is not None:
                self.trace.append((n.cur, sub))
            parts.append(self.section(sec))
        return self.combine(parts, lora)

    def combine(self, parts, lora):
        """A block's rendered sections (own text, then its sub-blocks) joined with ", " (blank ones
        skipped), plus its LoRA text (None = none)."""
        if len(parts) == 1:
            return _append_lora(parts[0], lora)
        return _append_lora(SUB_JOINER.join(p for p in parts if p.strip()), lora)


def expand(prompt, blocks, seed, *, domain=None, region=None, scope=None, lora=True, trace=None, occupied=None,
           picks=None, uses=None, forced=None, apply_bans=True, ban_events=None, bans=None,
           chance_events=None, nested_chance=False, occupied_out=None, marker=None, decisions_out=None,
           cache=None):
    """Expand ~name, ~name.sub, ~name*slot, %Category and %Category?NN with the v2 engine (one scope).

    `seed`: the image's Block seed (int). `scope`: the key prefix as a tuple / list of PARTS, joined with
    "/" (rng.key: each part a non-empty str or int without "/" or "|", else ValueError / TypeError), e.g.
    ("pos", "main"), ("neg", "main"), ("ad", "all", block, "tab0"), ("ad", "r1", block, "tab0").
    `domain` / `region` are the short form scope=(domain, region) (missing ones default to "pos" / "main");
    giving `scope` together with `domain` or `region` -> ValueError. Nothing given -> ("pos", "main").
    Keyword arguments and record shapes (the same as the removed v1 parser.expand had):
    trace [(parent, sub)] of automatic / drawn sub-blocks; picks (depth-0 random tokens, text order:
    {"kind": "category", "category", "block"} / {"kind": "slot", "name", "slot", "sub"}, a silenced one with
    "block" / "sub" None and "silenced": True, a lost / dropped chance token also "chance_lost": True);
    uses (every block use at any depth, insertion-start order: {"block", "via": "block" | "category" | "sub" |
    "slot", "depth"} plus "category" / "sub" / "slot" as applicable); forced {category: block}; apply_bans=False
    (no bans, no chance rolls, every %Cat?NN incl. ?0 expands as plain %Cat; a malformed %Cat?05 stays
    untouched in every mode); ban_events (bans.ban_lines shape);
    bans {banner: tokens} active from the start; chance_events (depth-0 %Cat?NN, chance.chance_lines
    shape); nested_chance=True: chance tokens roll but never take / check slots and report no events.
    `occupied`: slots occupied from outside ({slot: occupiers} or a set of slot names, applying to every
    block). `occupied_out`: if a dict, filled with the survivors' occupiers {slot: set of occupiers}
    (occupier tuples: (name, None) for a block-level use, (parent, sub) for a sub use, (parent, "*slot") for a
    slot draw; the given `occupied` is not copied into it).
    `marker`: the "Region marker in blocks" word (design notes 54.7) for the Couple-off path: when given
    (non-blank), every whole-word marker in block texts (own and sub-block texts; not inside a ~ / %
    token) is written as a new line, so it never reaches the model as text; the prompt itself is never
    touched. None / blank: no translation (output identical to calling without it). Keys never change.

    New ban event keys (see the module docstring): "ancestor" (a candidate / call that would ban its own
    ancestor block, "by" is the candidate itself), "cycle" (silenced as the loser of a ban cycle, "by" is
    the winner). Raises parser.BlockCycleError when a used block is nested deeper than MAX_DEPTH.

    `decisions_out` (DECIDED SIGNAL, for the health check): a seed-dependent decision is a keyed draw whose
    outcome the seed can change:
      - a %Cat / %Cat?NN rank (T/pick/...) over MORE than one candidate (not a forced pick);
      - a %Cat?NN chance roll (T/chance/...) with 0 < NN < 100 (only with apply_bans=True, unforced);
      - a ~name*slot draw (T/slotdraw/...) among more than one sub-block;
      - a Random sub-block roll (E/sub_roll/...) with 0 < chance < 100 (slot-less or slotted);
      - a Rule-2 slotted sub-block pick (E/sub_slot/...) among more than one candidate.
    Every such draw made at any time of the solve counts (also in a node that is later silenced, dropped
    or re-built: a superset of the draws visible in the result). Hence "no decision" GUARANTEES that every
    other seed gives the identical result (text and every record), because each draw then had only one
    possible outcome. If `decisions_out` is a list, the distinct keys of those draws are appended (order
    of first draw); if a dict, it is cleared and set to {"decided": bool, "keys": [keys]}. It is filled
    after the solve and before rendering, so it is also filled when rendering raises BlockCycleError
    (MAX_DEPTH); not when the solve itself raises.

    `cache`: optional dict owned by the caller and shared by several calls over the SAME blocks dict while
    it does not change (the health check: thousands of calls over one report); it memoizes the category
    pools (weights.category_pool) between the calls. Never reuse it after the blocks changed. None: no
    sharing (results are identical either way)."""
    _check_seed(seed)
    marker = _check_marker(marker)
    prefix = rng.key(*_scope_parts(scope, domain, region, ("pos", "main")))
    solver = _solve_one(prompt, blocks, seed, prefix, forced, apply_bans, nested_chance, bans, occupied, cache)
    _report_decisions(decisions_out, solver.decisions)
    return _render_one(solver, lora, trace, picks, uses, ban_events, chance_events, occupied_out, marker)


def _scope_parts(scope, domain, region, default):
    """The scope as a tuple of parts (see expand). `region` is None for expand_lines (no region part)."""
    if scope is not None:
        if domain is not None or region is not None:
            raise ValueError("give either scope= or domain= / region=, not both")
        if not isinstance(scope, (tuple, list)) or not scope:
            raise TypeError("scope must be a non-empty tuple or list of key parts")
        parts = tuple(scope)
    else:
        parts = (default[0] if domain is None else domain,)
        if len(default) > 1:
            parts += (default[1] if region is None else region,)
    rng.key(*parts)  # validates every part
    return parts


def _report_decisions(out, keys):
    """Fill a decisions_out target (see expand) from an ordered collection of decision keys."""
    if isinstance(out, list):
        for k in keys:
            if k not in out:
                out.append(k)
    elif isinstance(out, dict):
        out.clear()
        out["decided"] = bool(keys)
        out["keys"] = list(keys)


def _check_seed(seed):
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an int")


def _check_marker(marker):
    # None / blank -> None; a non-blank string -> stripped; anything else -> ValueError.
    if marker is not None and not isinstance(marker, str):
        raise ValueError("marker must be a string or None")
    return marker.strip() or None if marker else None


def _marker_re(marker):
    # The marker word as a whole word: no letter / digit / "_" on either side.
    return re.compile(f"(?<![{_WORD}])" + re.escape(marker) + f"(?![{_WORD}])")


def _solve_one(prompt, blocks, seed, prefix, forced, apply_bans, nested_chance, bans, occupied, cache=None):
    image = normalize_initial(bans) if apply_bans else {}
    solver = _Solver(prompt, blocks, seed, prefix, forced, apply_bans, bool(nested_chance), image, occupied,
                     cache=cache)
    solver.run()
    return solver


def _render_one(solver, lora, trace, picks, uses, ban_events, chance_events, occupied_out, marker=None):
    out = _Renderer(solver, lora, trace, picks, uses, ban_events, chance_events, marker).section(solver.root)
    if isinstance(occupied_out, dict):
        occupied_out.clear()
        for slot, who in solver.occupiers.items():
            occupied_out[slot] = set(who)
    return out.replace(_SILENT, "")


# =====================================================================================================
# Lines / Forge Couple regions / structural blocks (design notes 54.6, 54.7; step 2b, wired in by step 3c)
# =====================================================================================================

_LINES = "\x01lines"  # incompatible() result for a candidate that would add region lines (see _LineSolver)
_WORD = "A-Za-z0-9_"


def _roles(count, background):
    """Role labels of `count` lines in text order for Couple's background setting: "bg" for the
    background line (first / last / none), "r0", "r1", ... for the others in text order."""
    bg = regions.common_index(count, background)
    out, k = [], 0
    for i in range(count):
        if i == bg:
            out.append("bg")
        else:
            out.append(f"r{k}")
            k += 1
    return out


class _Breaks:
    """Where a text breaks into Couple lines and what each break is written as in the output.

    Template text: only the active separator itself (Couple's own rule; a template newline with another
    separator is plain text). Block texts (own text, sub-block texts):
      - marker unset: a new line or the active separator literally;
      - marker set (design notes 54.10): the marker word (whole word: no letter / digit / "_" on either
        side) and the active separator literally, but only the marker when the separator is a new line or
        blank-only. A block new line is then plain LAYOUT text, never a break.
    Output of a break: the separator and the marker are written as the separator; a block new line break
    (marker unset) is written as the separator when the separator is a new line or blank-only, else as
    " " + separator + " " (so "a\\nb" -> "a SEP b"). Output of a layout new line (marker set) in the
    "regions" result: `layout` (" " when the separator is a new line or blank-only, so Couple does not
    split there; None = written as is otherwise); the "single" result / expand() keep it as a new line.
    A break that overlaps a ~ / % token (e.g. a marker spelled inside a block name) is not a break."""

    def __init__(self, separator, marker):
        self.sep = separator
        newline_sep = separator == "\n" or not separator.strip()
        self.newline = separator if newline_sep else f" {separator} "
        self.layout = " " if (marker and newline_sep) else None
        alts = []
        if not (marker and newline_sep):
            alts.append(re.escape(separator))
        if marker:
            alts.append(_marker_re(marker).pattern)
        elif separator != "\n":
            alts.append(re.escape("\n"))
        self.block_re = re.compile("|".join(alts))
        self.template_re = re.compile(re.escape(separator))
        self._cache = {}

    def split(self, text, root, matches):
        """(spans, emits) of the breaks of `text` (root = the template rule)."""
        key = (text, root)
        found = self._cache.get(key)
        if found is None:
            spans, emits = [], []
            for b in (self.template_re if root else self.block_re).finditer(text):
                s, e = b.span()
                if e == s or any(m.start() < e and s < m.end() for m in matches):
                    continue
                spans.append((s, e))
                emits.append(self.newline if b.group(0) == "\n" and not root else self.sep)
            found = self._cache[key] = (spans, emits)
        return found


def couple_lines(text, separator, marker=None):
    """How many Forge Couple lines ONE block / sub-block text creates on its own (design notes 54.7 /
    54.10 item 2: the "Creates N Forge Couple region lines" warning and the health check): 1 + the number
    of its breaks under the block-text rule of _Breaks (the same rule expand_lines uses), for the ACTIVE
    Couple `separator` (already converted with couple.couple_separator; non-empty str) and the optional
    region `marker` word (None / blank = new lines break). ~ / % tokens in the text are not expanded (a
    break that overlaps one does not count, as in expand_lines). Not text / empty -> 1.
    Raises ValueError for a bad separator / marker, like expand_lines."""
    if not isinstance(separator, str) or not separator:
        raise ValueError("separator must be a non-empty string")
    marker = _check_marker(marker)
    if not isinstance(text, str) or not text:
        return 1
    return len(_Breaks(separator, marker).split(text, False, list(_TOKEN.finditer(text)))[0]) + 1


def template_pieces(prompt, separator):
    """How many Couple pieces the prompt TEMPLATE itself has (design notes 56 E2): 1 + the number of
    places the active Couple `separator` (already converted with couple.couple_separator; non-empty str)
    occurs in `prompt`, a separator overlapping a ~ / % token not counted. The template rule of _Breaks,
    exactly the "pieces" count expand_lines uses (the marker never applies to template text).
    Not text / empty -> 1. Raises ValueError for a bad separator, like expand_lines."""
    if not isinstance(separator, str) or not separator:
        raise ValueError("separator must be a non-empty string")
    if not isinstance(prompt, str) or not prompt:
        return 1
    return len(_Breaks(separator, None).split(prompt, True, list(_TOKEN.finditer(prompt)))[0]) + 1


class _LSection(_Section):
    __slots__ = ("spans", "emits", "split")


class _Multi:
    """Rendered text that spans several lines: texts[i] is line i's piece, joins[i] the break between
    piece i and i + 1 (the output separator text)."""
    __slots__ = ("texts", "joins")

    def __init__(self, texts, joins):
        self.texts, self.joins = texts, joins


def _as_multi(value):
    return value if isinstance(value, _Multi) else _Multi([value], [])


class _LineSolver(_Solver):
    """The engine solver with Couple line scopes (see expand_lines). Node identity between passes is
    n.order (token index path, the same in the one-scope engine)."""

    def __init__(self, prompt, blocks, seed, domain, forced, apply_bans, image_bans, breaks, background,
                 root_labels, skeleton, rejected):
        super().__init__(prompt, blocks, seed, None, forced, apply_bans, False, image_bans, None)
        self.domain = tuple(domain)  # scope parts; template line roles are appended
        self.br = breaks
        self.background = background
        self.root_labels = root_labels
        self.skeleton = skeleton          # {order: frozen decision} of the structural nodes
        self.rejected = rejected          # {(order, candidate)} that would add lines (54.6 stable count)
        self.skel_info = []               # [(cur, lines)] of the skeleton nodes (after prepare())
        self.n_lines = len(root_labels)
        self.bg_line = regions.common_index(self.n_lines, background)
        self.line_occ = {}                # line -> {slot: occupiers} of the survivors (stage 0)
        self._line_now = 0

    # ---- tree ----

    def prepare(self):
        """Dry build: line spans of the skeleton (static), then a clean state for run()."""
        self.root = self.build()
        self.skel_info = [(n.cur, frozenset(self.lines_of(n))) for n in self.nodes if n.skel]
        self.cursors.clear()
        self.opened.clear()

    def build(self):
        self.nodes = []
        text = self.prompt
        spans, emits = self.br.split(text, True, self.matches(text))
        prefixes = [rng.key(*self.domain, lab) for lab in self.root_labels]
        if len(prefixes) != len(spans) + 1:
            raise ValueError("template line labels do not match the template")
        sec, end = self.lsection(text, spans, emits, prefixes, 0, None, (), 0, (), 0, True)
        self.n_lines = end + 1
        self.bg_line = regions.common_index(self.n_lines, self.background)
        bg = self.bg_line
        self.nodes.sort(key=lambda n: n.line != bg)  # stable: background first (cycle winner, Tier 2)
        return sec

    def text_section(self, text, plain, lined, depth, parent, order, stage, ancestors, line, split):
        spans, emits = self.br.split(text, False, self.matches(text))
        if spans:
            # Block texts key their pieces by POSITION (owner 2026-12-14): a block text is not edited when
            # Couple's background setting flips, so each text line keeps its picks.
            prefixes = [f"{lined}/line/{i}" for i in range(len(spans) + 1)]
        else:
            prefixes = [plain]
        return self.lsection(text, spans, emits, prefixes, depth, parent, order, stage, ancestors, line, split)

    def lsection(self, text, spans, emits, prefixes, depth, parent, order, stage, ancestors, line, split):
        matches = self.matches(text)
        nodes = []
        counters = {p: ({}, {}, {}) for p in prefixes}  # per prefix: cat_occ, draw_occ, use_occ
        frag, bi, cur = 0, 0, line
        for idx, m in enumerate(matches):
            while bi < len(spans) and spans[bi][0] < m.start():
                bi += 1
                frag += 1
                if split:
                    cur += 1
            prefix = prefixes[frag]
            cat_occ, draw_occ, use_occ = counters[prefix]
            self._line_now = cur
            frozen = self.skeleton.get(order + (idx,))
            if frozen is not None:
                n = self.frozen_node(m, frozen, prefix, idx, depth, parent, order + (idx,), stage, ancestors,
                                     cat_occ, draw_occ)
            else:
                n = self.make(m, prefix, idx, depth, parent, order + (idx,), stage, ancestors, cat_occ, draw_occ)
            n.line = cur
            nodes.append(n)
            if n.kind == "raw":
                continue
            self.nodes.append(n)
            if n.cur is None:
                continue
            ukey = (f"sub/{n.cur}.{n.drawn if n.kind == 'draw' else n.sub}" if n.kind in ("sub", "draw")
                    else f"block/{n.cur}")
            k = use_occ.get(ukey, 0)
            use_occ[ukey] = k + 1
            n.exp = f"{prefix}/{ukey}#{k}"
            if frozen is not None:
                n.exp = frozen["exp"]
                self.opened.add((n.id, n.exp))
                if frozen["slotted"] is not None:
                    self.slotted[(n.id, n.exp)] = frozen["slotted"]
            if n.status is None and (n.id, n.exp) in self.opened:
                if depth + 1 > MAX_DEPTH:
                    n.overflow = True
                else:
                    n.sections, end = self.lchildren(n, cur)
                    if n.skel:
                        n.lines = range(cur, end + 1)
                        cur = end
        while bi < len(spans):
            bi += 1
            if split:
                cur += 1
        sec = _LSection(text, matches, nodes)
        sec.spans, sec.emits, sec.split = spans, emits, split
        return sec, cur

    def frozen_node(self, m, f, prefix, idx, depth, parent, order, stage, ancestors, cat_occ, draw_occ):
        n = _Node()
        n.id = (prefix, idx)
        n.token = m.group(0)
        n.depth, n.order, n.parent, n.ancestors, n.stage = depth, order, parent, ancestors, stage
        n.name = _parts(m)[1]
        n.kind, n.cur, n.sub, n.drawn, n.slot = f["kind"], f["cur"], f["sub"], f["drawn"], f["slot"]
        n.tier, n.chance, n.forced = f["tier"], f["chance"], f["forced"]
        n.skel = True
        if n.kind == "cat":
            cat_occ[n.name] = cat_occ.get(n.name, 0) + 1
            n.cands, n.cursor = [n.cur], 0
        elif n.kind == "draw":
            draw_occ[(n.name, n.slot)] = draw_occ.get((n.name, n.slot), 0) + 1
        return n

    def lchildren(self, n, line):
        blocks = self.blocks
        E = n.exp
        anc = n.ancestors + (n,)
        split = n.skel
        if n.kind in ("sub", "draw"):
            s = get_sub(blocks[n.cur], n.drawn if n.kind == "draw" else n.sub)
            sec, end = self.text_section(s["text"], E + "/text", E, n.depth + 1, n, n.order + (0,), n.stage, anc,
                                         line, split)
            return [(0, None, sec)], end
        block = blocks[n.cur]
        own = block.get("text")
        sec, end = self.text_section(own if isinstance(own, str) else "", E + "/text", E, n.depth + 1, n,
                                     n.order + (0,), n.stage, anc, line, split)
        secs = [(0, None, sec)]
        chosen = self.slotted.get((n.id, E))
        for i, s in enumerate(normalize_subs(block)):
            if s["slot"] is None:
                if s["mode"] == "exclude":
                    continue
                if s["mode"] == "random" and not self.roll(f"{E}/sub_roll/{s['name']}", sub_chance(s)):
                    continue
                stage = n.stage
            else:
                if chosen is None or s["name"] not in chosen[1]:
                    continue
                stage = chosen[0]
            P = f"{E}/subtext/{s['name']}"
            sec, end = self.text_section(s["text"], P, P, n.depth + 1, n, n.order + (i + 1,), stage, anc, end, split)
            secs.append((i + 1, s["name"], sec))
        return secs, end

    # ---- scopes ----

    def lines_of(self, n):
        return n.lines if (n.skel and n.lines is not None) else (n.line,)

    def can_attack(self, u, v):
        # Same line, or u reaches the background line (its bans apply in every region line).
        lu = self.lines_of(u)
        return v.line in lu or (self.bg_line is not None and self.bg_line in lu)

    def incompatible(self, cand, ancestors, node=None):
        line = node.line if (node is not None and node.line is not None) else self._line_now
        if node is not None and (node.order, cand) in self.rejected:
            return _LINES
        anc = super().incompatible(cand, ancestors, node)
        if anc is not None or not self.apply_bans or not self.skel_info:
            return anc
        bans = self.bans_of(cand)
        if not bans:
            return None
        for s_cur, s_lines in self.skel_info:  # structural immunity: the skeleton is never silenced
            if s_cur != cand and (line in s_lines or line == self.bg_line) and \
                    covers(bans, s_cur, self.blocks[s_cur]):
                return s_cur
        return None

    def tier2(self):
        bg = self.bg_line
        t1 = {}
        for n in self.parts:
            if n.stage == 0 and self.lab[n.id] == ALIVE and (n.skel or n.tier == 1):
                slot = self.node_slot(n)
                if slot is not None:
                    for line in self.lines_of(n):
                        t1.setdefault(line, set()).add(slot)
        final, drops = {}, {}
        for line in sorted(range(self.n_lines), key=lambda x: x != bg):
            taken = set(self.init_occ) | t1.get(line, set())
            if bg is not None and line != bg:
                taken |= final.get(bg, set())
            for n in self.parts:
                if n.line == line and not n.skel and n.stage == 0 and n.tier == 2 and self.lab[n.id] == ALIVE:
                    slot = block_slot(self.blocks[n.cur])
                    if slot is None:
                        continue
                    if slot in taken:
                        drops[n.id] = slot
                    else:
                        taken.add(slot)
            final[line] = taken
        if not drops:
            return False
        self.dropped.update(drops)
        self.cursors.clear()
        self.opened.clear()
        return True

    def final_occupiers(self):
        occ = {}
        for n in self.parts:
            if n.stage == 0 and (n.skel or n.tier in (1, 2)) and self.lab[n.id] == ALIVE:
                slot = self.node_slot(n)
                if slot is not None:
                    for line in self.lines_of(n):
                        occ.setdefault(line, {}).setdefault(slot, set()).add(self.occupier(n))
        self.line_occ = occ
        union = {}
        for per in occ.values():
            for slot, who in per.items():
                union.setdefault(slot, set()).update(who)
        return union

    def line_occupied(self, line, inherited=True):
        """{slot: occupiers} of `line`'s survivors, plus (inherited, region lines) the background's."""
        result = {}
        sources = [self.line_occ.get(line, {})]
        if inherited and self.bg_line is not None and line != self.bg_line:
            sources.append(self.line_occ.get(self.bg_line, {}))
        for occ in sources:
            for slot, who in occ.items():
                result.setdefault(slot, set()).update(who)
        return result

    def occupied_for(self, name, n=None):
        own = (name, None)
        result = set()
        line = n.lines[-1] if (n.skel and n.lines is not None) else n.line  # where its sub-blocks land
        for slot, who in self.line_occupied(line).items():
            if any(o != own for o in who):
                result.add(slot)
        return result

    def pending_stage(self, stage):
        return any(n.stage > stage for n in self.nodes)

    def slot_pool_ok(self, s):
        # Line solve: a slotted sub-block whose text has breaks would add lines (the line count is fixed).
        return not self.skeleton or not self.br.split(s["text"], False, self.matches(s["text"]))[0]

    def new_rejections(self):
        """{(order, candidate)} of the rendered non-structural nodes whose texts would add lines."""
        found = set()

        def walk(sec):
            for n in sec.nodes:
                if n.kind == "raw" or n.status is not None or self.lab.get(n.id) != ALIVE or not n.sections:
                    continue
                if not n.skel and any(s.spans for _, _, s in n.sections):
                    found.add((n.order, n.cur))
                    continue
                for _, _, s in n.sections:
                    walk(s)

        walk(self.root)
        return found - set(self.rejected)


def _structure(solver, br):
    """({order: frozen decision}, line count) of a solved tree (one-scope engine or line solver): a
    rendered node whose rendered texts contain a break is structural (its ancestors then are, too)."""
    frozen = {}
    lab = solver.lab

    def breaks(sec, root):
        total = len(br.split(sec.text, root, sec.matches)[0])
        for n in sec.nodes:
            if n.kind == "raw" or n.status is not None or lab.get(n.id) != ALIVE or not n.sections:
                continue
            per = [(i, breaks(s, False)) for i, _, s in n.sections]
            extra = sum(x for _, x in per)
            if extra:
                total += extra
                # The chosen slotted sub-blocks are frozen only when one of them adds lines; otherwise the
                # line solve chooses them again from its own line's slots (like any other block).
                slotted = None
                if n.kind in ("block", "cat"):
                    subs = normalize_subs(solver.blocks[n.cur])
                    if any(x and i > 0 and subs[i - 1]["slot"] is not None for i, x in per):
                        slotted = solver.slotted.get((n.id, n.exp))
                frozen[n.order] = {"kind": n.kind, "cur": n.cur, "sub": n.sub, "drawn": n.drawn, "slot": n.slot,
                                   "exp": n.exp, "tier": n.tier, "chance": n.chance, "forced": n.forced,
                                   "slotted": slotted}
        return total

    return frozen, breaks(solver.root, True) + 1


class _Rec(list):
    """Record list of the line renderer: append() stores (current line, entry)."""

    def __init__(self, renderer):
        super().__init__()
        self.r = renderer

    def append(self, item):
        super().append((self.r.stack[-1], item))


class _LineRenderer(_Renderer):
    def __init__(self, solver):
        self.stack = [0]
        self.rec = {k: _Rec(self) for k in ("trace", "picks", "uses", "ban_events", "chance_events")}
        r = self.rec
        super().__init__(solver, False, r["trace"], r["picks"], r["uses"], r["ban_events"], r["chance_events"])

    def node(self, n):
        self.stack.append(n.line)
        try:
            return super().node(n)
        finally:
            self.stack.pop()

    def event(self, kind, by, **details):
        if details.get("ancestor") == _LINES:
            del details["ancestor"]
            details["lines"] = True
        super().event(kind, by, **details)

    def layout(self, sec, text):
        """Plain text of a BLOCK text section with its layout new lines (never breaks here: the break
        spans are cut out before) written as _Breaks.layout (54.10); template text is never touched."""
        rep = self.s.br.layout
        if rep is None or sec is self.s.root or "\n" not in text:
            return text
        return text.replace("\n", rep)

    def plain(self, sec, a, b, marks):
        return self.layout(sec, super().plain(sec, a, b, marks))

    def section(self, sec):
        if not getattr(sec, "split", False):
            return super().section(sec)
        texts, joins = [""], []
        spans, emits = sec.spans, sec.emits
        bi = 0

        def plain(a, b):
            nonlocal bi
            while bi < len(spans) and spans[bi][1] <= b:
                s, e = spans[bi]
                texts[-1] += self.layout(sec, sec.text[a:s])
                joins.append(emits[bi])
                texts.append("")
                a = e
                bi += 1
            texts[-1] += self.layout(sec, sec.text[a:b])

        pos = 0
        for m, n in zip(sec.matches, sec.nodes):
            plain(pos, m.start())
            r = _as_multi(self.node(n))
            texts[-1] += r.texts[0]
            joins.extend(r.joins)
            texts.extend(r.texts[1:])
            pos = m.end()
        plain(pos, len(sec.text))
        lines = self.lines()
        texts = [_clean(t, lines=lines) if _SILENT in t else t for t in texts]
        return _Multi(texts, joins) if len(texts) > 1 else texts[0]

    def combine(self, parts, lora):
        if all(isinstance(p, str) for p in parts):
            return super().combine(parts, lora)
        acc = _Multi(list(_as_multi(parts[0]).texts), list(_as_multi(parts[0]).joins))
        for p in parts[1:]:
            pm = _as_multi(p)
            a, b = acc.texts[-1], pm.texts[0]
            if a.strip() and b.strip():
                acc.texts[-1] = a + SUB_JOINER + b
            elif b.strip():
                acc.texts[-1] = b
            elif not a.strip():
                acc.texts[-1] = ""
            acc.joins.extend(pm.joins)
            acc.texts.extend(pm.texts[1:])
        return acc


def _append_loras(text, loras):
    # LoRA texts joined with ", " at the end of `text` (section 52 rule); trailing whitespace and one trailing
    # "," of the text are dropped first. A blank text gets just the LoRAs.
    if not loras:
        return text
    joined = SUB_JOINER.join(loras)
    base = text.rstrip()
    if base.endswith(","):
        base = base[:-1].rstrip()
    return base + SUB_JOINER + joined if base else joined


def first_uses(blocks, *use_lists):
    """{category: block} of the first use per category (54.3 / O6: the ADetailer forced map), over the
    uses lists (expand(uses=...) shape) in the given order, each in its own order. Every use counts,
    whatever produced it (~block, ~block.sub, ~block*slot, %Cat, %Cat?NN, at any depth), so the order is
    the text order of the expanded text. Uses of unknown blocks or blocks without a str category, and
    entries that are not dicts, are skipped. Never raises for odd input; None lists count as empty."""
    found = {}
    for uses in use_lists:
        for u in uses or ():
            if not isinstance(u, dict):
                continue
            name = u.get("block")
            b = blocks.get(name) if isinstance(name, str) else None
            cat = b.get("category") if isinstance(b, dict) else None
            if isinstance(cat, str) and cat not in found:
                found[cat] = name
    return found


_first_uses = first_uses  # old private name


def _extend(target, items):
    if target is not None:
        target.extend(items)


def expand_lines(prompt, blocks, seed, *, separator, background, marker=None, domain=None, scope=None, lora=True,
                 trace=None, picks=None, uses=None, forced=None, apply_bans=True, ban_events=None, bans=None,
                 chance_events=None, occupied_out=None, decisions_out=None):
    """Expand `prompt` for Forge Couple Basic mode: the final lines Couple will split the expanded text into,
    each its own scope (design notes 54.6 / 54.7). Returns (text, structure).

    `scope`: the DOMAIN part of the keys as a tuple / list of parts (default ("pos",)); the template line
    roles ("main", "bg", "r0", ...) are appended to it (see KEYS, where "{domain}" means these parts
    joined with "/"). `domain=` is the short form scope=(domain,); both given -> ValueError.
    `decisions_out`: as expand(), over every solve this call runs (the one-scope solve, the first line
    solve and every line solve), so "no decision" again guarantees the identical result for every seed.

    `separator`: the ACTIVE Couple separator (already converted with couple.couple_separator; non-empty
    str). `background`: None, "first" or "last" (Couple's background line). `marker`: optional extra
    region-marker word for block texts (None / blank = new lines break; set = new lines in block texts are
    layout text, see BREAKS). Other arguments as expand(); the
    records get REGION_KEY ("region": index among the non-background lines, None = background line) in
    "regions" mode and are appended in text order of the final text; `occupied_out` gets the union of
    every line's survivors (per-line maps are in `structure`).

    BREAKS. Template: the separator only. Block texts (own / sub-block texts), marker unset: a new line or
    the separator literally. Marker set (54.10): a new line in a block text is NOT a break (layout text);
    the breaks are the marker word and the separator literally, or only the marker word when the separator
    is a new line / blank-only (_Breaks). In the output a break from a block text is written as the
    separator (a new line break as " SEP " when SEP is not a new line); a layout new line is written as " "
    in the "regions" result when the separator is a new line / blank-only (Couple would split there), else
    as is; template text is never converted. Only real breaks count for lines, structure and the
    "{E}/line/{i}" positions (KEYS).
    Text before the first / after the last break of a block joins the line its token is on, as Couple
    sees it. A block whose rendered text contains a break is STRUCTURAL (no flag).

    LINE COUNT. Couple needs 3 lines with a background line, 2 without ("needed"); with fewer it switches
    itself off for the generation. When the template alone has fewer pieces than needed, it is first solved
    as ONE scope with the keys pos/main, exactly expand(); if the line count of that result is below
    "needed", that result IS the answer (kind "single", text and records identical to expand(...,
    marker=marker), see MARKER WITHOUT LINES). Otherwise
    the structural nodes of that solve (the template alone having enough pieces: of a first solve with one
    scope per template piece) are frozen (picks, expansion keys; their chosen slotted sub-blocks only when
    one of those adds lines, else the line solve chooses them from the slots of the line their texts land
    on, leaving out sub-blocks whose text has breaks) and the lines are solved: kind "regions".

    LINE SOLVE. Every line is a scope at every depth (slot tiers, bans, forced picks). The background line
    is solved first; its survivors' bans and slots apply in every other line; region lines never affect
    each other or the background. A structural node's bans / slot apply in every line it spans (all lines
    when it spans the background line). Nothing can silence the structure: a candidate banning a
    structural block in its scope is skipped / silenced like an ancestor (ban event key "ancestor"), and a
    non-structural token whose pick would add lines is skipped / silenced (ban event key "lines": True), so
    the line count never changes during the solve. LoRAs: every block LoRA once, in order of first use
    (background line first, then the other lines in text order), at the end of the LAST line.

    KEYS. Template pieces: "{domain}/{role}" when the template alone has enough pieces, else "{domain}/main"
    for the whole template (a template piece role is computed from the template's own piece count; the
    user moves the background line by hand when switching Couple's First <-> Last, so roles fit). A
    block / sub-block text with its own breaks: each of its pieces gets "{E}/line/{i}" ("{E}/subtext/{S}/
    line/{i}" for automatic sub-blocks), i = 0-based POSITION of the piece within that text's own pieces
    (a block text is not edited when the background setting flips, so each text line keeps its picks).
    Occurrence counters (#n) run per piece. Everything else as expand().

    MARKER WITHOUT LINES. In the "single" result a marker word in block texts (whole word, outside ~ / %
    tokens, as _Breaks) is written as a new line, exactly expand(..., marker=marker); block new lines
    (layout text: never written as " " here), a literal separator in a block text and all template text
    stay as written.

    STRUCTURE (dict):
      "kind": "regions" | "single"; "needed": 2 | 3; "separator"; "background"; "marker";
      "lines": one dict per final line in text order:
        "index" (0-based), "role" ("bg", "r0", ... ; "main" for single), "region" (REGION_KEY value),
        "text" (the line as Couple sees it, stripped; the last line carries the LoRAs; single: the text),
        "uses", "picks", "trace", "ban_events", "chance_events" (that line's records, same dicts as the
        caller's lists), "own_occupied" ({slot: occupiers} of the line's survivors; a structural node counts
        in every line it spans), "occupied" (own + the background line's, for region lines),
        "forced" ({category: block}: first use per category in text order, own line first, then the
        background line's; for ADetailer texts of that line).
    Raises parser.BlockCycleError like expand(); ValueError for a bad separator / background / marker."""
    _check_seed(seed)
    if not isinstance(separator, str) or not separator:
        raise ValueError("separator must be a non-empty string")
    if background not in regions.BACKGROUNDS:
        raise ValueError("background must be None, 'first' or 'last'")
    marker = _check_marker(marker)
    br = _Breaks(separator, marker)
    needed = 2 if background is None else 3
    image = normalize_initial(bans) if apply_bans else {}
    pieces = len(br.split(prompt, True, list(_TOKEN.finditer(prompt)))[0]) + 1
    head = {"needed": needed, "separator": separator, "background": background, "marker": marker}
    domain = _scope_parts(scope, domain, None, ("pos",))
    decided = {}

    final = None
    if pieces < needed:
        one = _solve_one(prompt, blocks, seed, rng.key(*domain, "main"), forced, apply_bans, False, bans, None)
        decided.update(one.decisions)
        skeleton, count = _structure(one, br)
        if count < needed:
            _report_decisions(decisions_out, decided)
            return _single(one, blocks, lora, trace, picks, uses, ban_events, chance_events, occupied_out, head,
                           marker)
        labels = ["main"] * pieces  # the whole template stays ONE text keyed like the one-scope solve
    else:
        labels = _roles(pieces, background)
        first = _LineSolver(prompt, blocks, seed, domain, forced, apply_bans, image, br, background, labels, {},
                            frozenset())
        first.run()
        decided.update(first.decisions)
        skeleton, _ = _structure(first, br)
        if not skeleton:
            final = first
    rejected = set()
    while final is None:
        solver = _LineSolver(prompt, blocks, seed, domain, forced, apply_bans, image, br, background, labels,
                             skeleton, frozenset(rejected))
        solver.prepare()
        solver.run()
        decided.update(solver.decisions)
        new = solver.new_rejections()
        if not new:
            final = solver
        elif len(rejected) > _ROUND_LIMIT:
            raise BlockCycleError("Region lines could not be resolved")
        rejected |= new
    _report_decisions(decisions_out, decided)
    return _regions(final, blocks, lora, trace, picks, uses, ban_events, chance_events, occupied_out, head)


def _single(solver, blocks, lora, trace, picks, uses, ban_events, chance_events, occupied_out, head, marker):
    tr, pk, us, ev, ce, occ = [], [], [], [], [], {}
    text = _render_one(solver, lora, tr, pk, us, ev, ce, occ, marker)
    for target, items in ((trace, tr), (picks, pk), (uses, us), (ban_events, ev), (chance_events, ce)):
        _extend(target, items)
    if isinstance(occupied_out, dict):
        occupied_out.clear()
        occupied_out.update({slot: set(who) for slot, who in occ.items()})
    line = {"index": 0, "role": "main", "region": None, "text": text, "uses": us, "picks": pk, "trace": tr,
            "ban_events": ev, "chance_events": ce, "own_occupied": occ,
            "occupied": {slot: set(who) for slot, who in occ.items()}, "forced": _first_uses(blocks, us)}
    return text, dict(head, kind="single", lines=[line])


def _regions(solver, blocks, lora, trace, picks, uses, ban_events, chance_events, occupied_out, head):
    r = _LineRenderer(solver)
    res = _as_multi(r.section(solver.root))
    texts = [t.replace(_SILENT, "") for t in res.texts]
    n = len(texts)
    if n != solver.n_lines:
        raise RuntimeError(f"expand_lines: rendered {n} lines, expected {solver.n_lines}")
    roles = _roles(n, solver.background)
    region_of = [None if role == "bg" else int(role[1:]) for role in roles]
    per = [{"trace": [], "picks": [], "uses": [], "ban_events": [], "chance_events": []} for _ in range(n)]
    targets = {"trace": trace, "picks": picks, "uses": uses, "ban_events": ban_events, "chance_events": chance_events}
    for kind, rec in r.rec.items():
        for line, item in rec:
            if isinstance(item, dict):
                item = {**item, regions.REGION_KEY: region_of[line]}
            per[line][kind].append(item)
            if targets[kind] is not None:
                targets[kind].append(item)
    bg = solver.bg_line
    if lora:
        order = ([bg] if bg is not None else []) + [i for i in range(n) if i != bg]
        names = []
        for i in order:
            for u in per[i]["uses"]:
                if u["block"] not in names:
                    names.append(u["block"])
        loras = [t for t in (block_lora(blocks.get(x)) for x in names) if t is not None]
        texts[-1] = _append_loras(texts[-1], loras)
    out = texts[0] + "".join(j + t for j, t in zip(res.joins, texts[1:]))
    lines = []
    for i in range(n):
        own = {slot: set(who) for slot, who in solver.line_occ.get(i, {}).items()}
        bg_uses = per[bg]["uses"] if (bg is not None and i != bg) else []
        lines.append({"index": i, "role": roles[i], "region": region_of[i], "text": texts[i].strip(),
                      **per[i], "own_occupied": own, "occupied": solver.line_occupied(i),
                      "forced": _first_uses(blocks, per[i]["uses"], bg_uses)})
    if isinstance(occupied_out, dict):
        occupied_out.clear()
        for slot, who in solver.occupiers.items():
            occupied_out[slot] = set(who)
    return out, dict(head, kind="regions", lines=lines)
