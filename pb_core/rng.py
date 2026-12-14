"""Keyed random numbers for PromptBlocks (design notes section 54.1). Pure Python, no WebUI imports.

There is no random.Random stream: every decision draws its own number from a hash of
(Block seed, key), so a decision never depends on how many other decisions came before it.

REPRODUCIBILITY CONTRACT ("PromptBlocks rng: 2")
Everything below is frozen once released. Changing any of it changes the picks of every image
made with the same Block seed, so a change needs a new rng version number.

1. Hash: hashlib.blake2s (default 32-byte digest, no key, no salt / person) over the UTF-8 bytes of
       "pb2|{seed}|{key}"                      for uniform() / roll()
       "pb2|{seed}|{key}|{name}"               for the candidate `name` in rank_weighted() / pick_weighted()
   `seed` is written as a Python int in decimal (`str(int)`, "-" for negatives, no "+", no leading zeros).
   `key` must not contain "|" (ValueError), so the three "|" are always the separators and a candidate
   message can never equal a uniform() message; `name` is the rest of the string and may contain
   anything. rank_weighted hashes "pb2|{seed}|{key}|" once and appends each name to a copy of that
   midstate (h0.copy().update(name)), which gives the same digest as hashing the whole string.
2. Number: v = first 8 digest bytes as a big-endian unsigned int; u = ((v >> 11) + 0.5) / 2**53.
   In float64 the top value (v >> 11 == 2**53 - 1) rounds to exactly 1.0; that one case is mapped
   to 1 - 2**-53 (the largest double below 1). The smallest value is 2**-54. So u is in the open
   interval (0, 1): never exactly 0 or 1 (log(-log u) is always finite).
3. roll(seed, key, percent): percent <= 0 -> False, percent >= 100 -> True, else u < percent / 100.
   A percent that is not a real number (str, None, bool) or is NaN -> False. Monotone: a seed that
   wins at 30 wins at 50.
4. rank_weighted(seed, key, items): weighted rendezvous hashing / exponential racing. For each
   (name, weight): score = log(-log(u_name)) - log(weight); result = names sorted by (score, name)
   ascending. P(first == name) = weight / sum(weights). Removing a candidate never changes the
   relative order of the others.
   Skipped candidates (defensive, the caller normally filters): weight not a real number (str,
   None, bool), NaN, +-inf, or <= 0. A name that is not a str is skipped. Duplicate names: only the
   first occurrence counts.
5. Keys are built with key(*parts): parts joined with "/". A part is a str or int, must be
   non-empty and must not contain "/" or "|" (ValueError). Because no part contains the joiner,
   different part lists always give different keys. Inside one part, the characters "#", ".", "*"
   are free for the caller's own structure (e.g. "PChar#0", "saber.armor#1", "saber*Outfit#0");
   block / category / sub names match [A-Za-z][A-Za-z0-9_]* and never contain them.
"""

import hashlib
import math
from numbers import Real

VERSION = 2

_PREFIX = "pb2"
_SCALE = 1.0 / (1 << 53)
_MAX_U = 1.0 - _SCALE  # largest double below 1.0


def _seed_str(seed):
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"seed must be an int, got {type(seed).__name__}")
    return str(int(seed))


def _key_str(key):
    if not isinstance(key, str):
        raise TypeError(f"key must be a str, got {type(key).__name__}")
    if "|" in key:
        raise ValueError(f"key must not contain '|': {key!r}")
    return key


def _to_unit(digest):
    v = int.from_bytes(digest[:8], "big")
    u = ((v >> 11) + 0.5) * _SCALE
    # (2**53 - 0.5) / 2**53 is not a double and rounds to 1.0; that single top value maps to the
    # largest double below 1 instead (contract point 2).
    return u if u < 1.0 else _MAX_U


def _base(seed, key):
    return f"{_PREFIX}|{_seed_str(seed)}|{_key_str(key)}"


def key(*parts):
    """Build a key from parts joined with "/". Each part: non-empty str or int, without "/" or "|"."""
    if not parts:
        raise ValueError("key needs at least one part")
    out = []
    for p in parts:
        if isinstance(p, bool) or not isinstance(p, (str, int)):
            raise TypeError(f"key part must be str or int, got {type(p).__name__}")
        s = str(p)
        if not s:
            raise ValueError("key part must not be empty")
        if "/" in s or "|" in s:
            raise ValueError(f"key part must not contain '/' or '|': {s!r}")
        out.append(s)
    return "/".join(out)


def uniform(seed, key):
    """Deterministic number in the open interval (0, 1) for (seed, key)."""
    return _to_unit(hashlib.blake2s(_base(seed, key).encode("utf-8")).digest())


def _valid_percent(percent):
    return isinstance(percent, Real) and not isinstance(percent, bool) and not math.isnan(percent)


def roll(seed, key, percent):
    """True with probability percent / 100. <= 0 never, >= 100 always, invalid / NaN never."""
    if not _valid_percent(percent):
        return False
    if percent <= 0:
        return False
    if percent >= 100:
        return True
    return uniform(seed, key) < percent / 100.0


def _valid_weight(w):
    return (isinstance(w, Real) and not isinstance(w, bool)
            and math.isfinite(w) and w > 0)


def _scored(seed, key, items):
    """(score, name) for every usable candidate, first occurrence of each name only."""
    h0 = hashlib.blake2s((_base(seed, key) + "|").encode("utf-8"))
    seen = set()
    out = []
    for name, w in items:
        if not isinstance(name, str) or name in seen or not _valid_weight(w):
            continue
        seen.add(name)
        h = h0.copy()
        h.update(name.encode("utf-8"))
        u = _to_unit(h.digest())
        out.append((math.log(-math.log(u)) - math.log(w), name))
    return out


def rank_weighted(seed, key, items):
    """Names of `items` ([(name, weight)]) in weighted random order; the first is the pick.
    Skipped: invalid / non-positive weights, non-str names, repeated names. Empty -> []."""
    return [name for _, name in sorted(_scored(seed, key, items))]


def pick_weighted(seed, key, items, exclude=()):
    """The first entry of rank_weighted() that is not in `exclude`, or None. O(n), no sort."""
    excl = exclude if isinstance(exclude, (set, frozenset, dict)) else set(exclude)
    best = None
    for entry in _scored(seed, key, items):
        if entry[1] in excl:
            continue
        if best is None or entry < best:
            best = entry
    return None if best is None else best[1]
