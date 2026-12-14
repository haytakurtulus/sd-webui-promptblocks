"""Randomness engine v2 for ONE scope (design notes section 54, step 2a). Pure Python, no WebUI imports.

NOT wired in yet: parser.expand() is still what generate / preview / ADetailer call. engine.expand() has the
same keyword arguments and record shapes so step 3 can swap the callers. Couple lines (54.6 line splitting,
54.7 separator / marker translation) are step 2b: here the whole prompt is one line, one scope.

Every decision is keyed (pb_core/rng.py, "PromptBlocks rng: 2"); there is no random.Random stream, so a
decision never depends on how many other decisions came before it.

KEY GRAMMAR (part of the rng: 2 contract; every key is "/"-joined, see rng.key)

    scope prefix    S = "{domain}/{region}"                         e.g. "pos/main"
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
      to it (unknown / empty-pool tokens are not tokens of the engine and do not count).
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

from . import rng
from .bans import block_bans, covers, normalize_initial, reaches_chance
from .lora import block_lora
from .parser import (BLOCK_SYMBOL, CATEGORY_SYMBOL, MAX_DEPTH, SLOT_DRAW_SEPARATOR, SUB_JOINER, _SILENT, _TOKEN,
                     BlockCycleError, _append_lora, _chance_part, _clean, _parts, _slot_part, slot_draw_candidates)
from .subs import block_slot, get_sub, normalize_subs, sub_chance
from .weights import block_weight, category_pool

UNDEC, ALIVE, DEAD, GONE = 0, 1, 2, 3
_ROUND_LIMIT = 100000  # defensive only; the solve is finite by construction


class _Node:
    __slots__ = ("id", "kind", "token", "depth", "order", "parent", "ancestors", "stage", "name", "sub", "slot",
                 "chance", "tier", "status", "cur", "drawn", "cands", "cursor", "forced", "exp", "sections",
                 "overflow", "anc_block", "skipped_anc")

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


class _Section:
    __slots__ = ("text", "matches", "nodes")

    def __init__(self, text, matches, nodes):
        self.text, self.matches, self.nodes = text, matches, nodes


class _Solver:
    def __init__(self, prompt, blocks, seed, prefix, forced, apply_bans, nested_chance, image_bans, occupied):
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

    # ---- small helpers ----

    def bans_of(self, name):
        found = self._bans.get(name)
        if found is None:
            found = self._bans[name] = block_bans(self.blocks.get(name)) if self.apply_bans else []
        return found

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

    def fixed(self, category):
        f = self.forced.get(category)
        return f if isinstance(f, str) and isinstance(self.blocks.get(f), dict) else None

    def incompatible(self, cand, ancestors):
        """Name of the first ancestor block that `cand`'s bans cover (ancestor immunity), else None."""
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
                n.drawn = cands[0] if len(cands) == 1 else rng.pick_weighted(
                    self.seed, f"{prefix}/slotdraw/{name}{SLOT_DRAW_SEPARATOR}{draw}#{k}", [(c, 1) for c in cands])
            elif sub is not None:
                if get_sub(block, sub) is None:
                    return n
                n.kind, n.sub = "sub", sub
            else:
                n.kind = "block"
            n.cur = name
            anc = self.incompatible(name, ancestors)
            if anc is not None:
                n.status, n.anc_block = "ancestor", anc
            return n
        pool = category_pool(blocks, name)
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
            if fixed is None and not rng.roll(self.seed, f"{prefix}/chance/{name}#{k}", chance):
                n.status = "lost"
                return n
            if n.id in self.dropped:
                n.status = "dropped"
                return n
        if fixed is not None:
            n.cands, n.forced = [fixed], True
        else:
            n.cands = self.ranked(f"{prefix}/pick/{name}#{k}", pool)
        cursor = self.cursors.get(n.id)
        if cursor is None:
            cursor = 0
            skipped = []
            while cursor < len(n.cands):
                anc = self.incompatible(n.cands[cursor], ancestors)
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
            s = get_sub(blocks[n.cur], n.drawn if n.kind == "draw" else n.sub)
            return [(0, None, self.section(s["text"], E + "/text", n.depth + 1, n, n.order + (0,), n.stage, anc))]
        block = blocks[n.cur]
        own = block.get("text")
        secs = [(0, None, self.section(own if isinstance(own, str) else "", E + "/text", n.depth + 1, n,
                                       n.order + (0,), n.stage, anc))]
        chosen = self.slotted.get((n.id, E))
        for i, s in enumerate(normalize_subs(block)):
            if s["slot"] is None:
                if s["mode"] == "exclude":
                    continue
                if s["mode"] == "random" and not rng.roll(self.seed, f"{E}/sub_roll/{s['name']}", sub_chance(s)):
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
            return get_sub(self.blocks[n.cur], n.sub)["slot"]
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
            if n.stage < stage:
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
                    if u is v or u.stage > v.stage or v in u.ancestors:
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

    def alive_banners(self):
        return [(u, self.bans_of(u.cur)) for u in self.parts if self.lab[u.id] == ALIVE and self.bans_of(u.cur)]

    def covering(self, v, cand, alive):
        """Block names of the ALIVE banners and image banners that cover candidate `cand` of node v (never
        v's own descendants)."""
        found = []
        for u, bans in alive:
            if u is v or u.stage > v.stage or v in u.ancestors:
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
                    anc = self.incompatible(c, v.ancestors)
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

    def occupied_for(self, name):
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
            subs = [s for s in normalize_subs(self.blocks[n.cur]) if s["slot"] is not None]
            if not subs:
                continue
            busy = self.occupied_for(n.cur)
            pools = {}
            for s in subs:
                pool = pools.setdefault(s["slot"], [])
                if s["slot"] in busy or s["mode"] == "exclude":
                    continue
                if s["mode"] == "random" and not rng.roll(self.seed, f"{n.exp}/sub_roll/{s['name']}", sub_chance(s)):
                    continue
                pool.append(s["name"])
            chosen = set()
            for slot, pool in pools.items():
                if len(pool) == 1:
                    chosen.add(pool[0])
                elif pool:
                    chosen.add(rng.pick_weighted(self.seed, f"{n.exp}/sub_slot/{slot}", [(p, 1) for p in pool]))
            self.slotted[(n.id, n.exp)] = (stage + 1, frozenset(chosen))
            made = made or bool(chosen)
        return made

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
            if not self.select_slotted(stage):
                break
            stage += 1
        self.root = self.build()
        self.label(stage + 1)  # every node frozen: final labels


class _Renderer:
    def __init__(self, solver, lora, trace, picks, uses, ban_events, chance_events):
        self.s = solver
        self.added = set() if lora else None
        self.trace, self.picks, self.uses = trace, picks, uses
        self.ban_events, self.chance_events = ban_events, chance_events
        self.alive = solver.alive_banners()
        self._lines = None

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
        for m, n in zip(sec.matches, sec.nodes):
            out.append(sec.text[pos:m.start()])
            out.append(self.node(n))
            pos = m.end()
        out.append(sec.text[pos:])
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
                     if CATEGORY_SYMBOL + n.name in bans and n not in u.ancestors]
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
            return _append_lora(self.section(n.sections[0][2]), lora)
        if n.kind == "sub":
            lora = self.claim(n.cur)
            self.use(n.cur, "sub", n.depth, sub=n.sub)
            return _append_lora(self.section(n.sections[0][2]), lora)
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
        if len(parts) == 1:
            return _append_lora(parts[0], lora)
        return _append_lora(SUB_JOINER.join(p for p in parts if p.strip()), lora)


def expand(prompt, blocks, seed, *, domain="pos", region="main", lora=True, trace=None, occupied=None,
           picks=None, uses=None, forced=None, apply_bans=True, ban_events=None, bans=None,
           chance_events=None, nested_chance=False, occupied_out=None):
    """Expand ~name, ~name.sub, ~name*slot, %Category and %Category?NN with the v2 engine (one scope).

    `seed`: the image's Block seed (int). `domain` / `region` form the key prefix "{domain}/{region}".
    The keyword arguments and record shapes mirror parser.expand():
    trace [(parent, sub)] of automatic / drawn sub-blocks; picks (depth-0 random tokens, text order);
    uses (every block use at any depth, insertion-start order); forced {category: block}; apply_bans=False
    (no bans, no chance rolls, every %Cat?NN expands as plain %Cat); ban_events (bans.ban_lines shape);
    bans {banner: tokens} active from the start; chance_events (depth-0 %Cat?NN, chance.chance_lines
    shape); nested_chance=True: chance tokens roll but never take / check slots and report no events.
    `occupied`: slots occupied from outside ({slot: occupiers} or a set of slot names, applying to every
    block). `occupied_out`: if a dict, filled with the survivors' occupiers {slot: set of occupiers}
    (occupier tuples as parser.slot_occupiers; the given `occupied` is not copied into it).

    New ban event keys (see the module docstring): "ancestor" (a candidate / call that would ban its own
    ancestor block, "by" is the candidate itself), "cycle" (silenced as the loser of a ban cycle, "by" is
    the winner). Raises parser.BlockCycleError when a used block is nested deeper than MAX_DEPTH."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an int")
    prefix = rng.key(domain, region)
    image = normalize_initial(bans) if apply_bans else {}
    solver = _Solver(prompt, blocks, seed, prefix, forced, apply_bans, bool(nested_chance), image, occupied)
    solver.run()
    out = _Renderer(solver, lora, trace, picks, uses, ban_events, chance_events).section(solver.root)
    if isinstance(occupied_out, dict):
        occupied_out.clear()
        for slot, who in solver.occupiers.items():
            occupied_out[slot] = set(who)
    return out.replace(_SILENT, "")
