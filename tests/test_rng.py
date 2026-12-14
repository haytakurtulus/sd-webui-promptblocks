"""pb_core.rng: keyed RNG for randomness engine v2 (design notes section 54.1).
Property tests over fixed seed ranges (no hypothesis library) plus golden vectors that lock the
"PromptBlocks rng: 2" contract. Pure: no data/ folder is touched."""

import hashlib
import math
import time

import pytest

from pb_core import rng

K = "pos/main/pick/PChar#0"


# --- hash / uniform -------------------------------------------------------------------------------

def test_uniform_matches_documented_formula():
    for seed, key in [(0, K), (-5, "x"), (2**40, "ad/all/saber/tab0/pick/PEye#0"), (3, "")]:
        d = hashlib.blake2s(f"pb2|{seed}|{key}".encode("utf-8")).digest()
        v = int.from_bytes(d[:8], "big")
        assert rng.uniform(seed, key) == ((v >> 11) + 0.5) / 2**53


def test_uniform_open_interval_and_deterministic():
    for s in range(3000):
        u = rng.uniform(s, K)
        assert 0.0 < u < 1.0
        assert rng.uniform(s, K) == u


def test_uniform_extremes_never_0_or_1():
    assert rng._to_unit(b"\x00" * 32) == 0.5 / 2**53
    hi = rng._to_unit(b"\xff" * 32)  # raw formula would round to exactly 1.0
    assert hi == 1.0 - 2**-53
    assert 0.0 < hi < 1.0
    nxt = rng._to_unit((((2**53 - 2) << 11).to_bytes(8, "big")) + b"\x00" * 24)
    assert nxt == (2**53 - 2 + 0.5) / 2**53 < hi  # the clamp only touches the top value


def test_uniform_differs_by_key_and_seed():
    by_seed = {rng.uniform(s, K) for s in range(2000)}
    assert len(by_seed) == 2000
    by_key = {rng.uniform(7, f"pos/main/pick/C{i}#0") for i in range(2000)}
    assert len(by_key) == 2000
    assert rng.uniform(1, "a") != rng.uniform(1, "b")
    assert rng.uniform(1, "a") != rng.uniform(2, "a")
    assert rng.uniform(-1, "a") != rng.uniform(1, "a")


def test_uniform_mean_is_half():
    n = 20000
    mean = sum(rng.uniform(s, K) for s in range(n)) / n
    assert abs(mean - 0.5) < 0.01


def test_uniform_rejects_bad_inputs():
    with pytest.raises(ValueError):
        rng.uniform(1, "a|b")
    with pytest.raises(TypeError):
        rng.uniform("1", "a")
    with pytest.raises(TypeError):
        rng.uniform(1.0, "a")
    with pytest.raises(TypeError):
        rng.uniform(True, "a")
    with pytest.raises(TypeError):
        rng.uniform(1, None)


# --- key helper -----------------------------------------------------------------------------------

def test_key_joins_with_slash():
    assert rng.key("pos", "main", "pick", "PChar#0") == "pos/main/pick/PChar#0"
    assert rng.key("ad", "r1", "saber", "tab", 0) == "ad/r1/saber/tab/0"
    assert rng.key("pos", "main", "sub", "saber.armor#1") == "pos/main/sub/saber.armor#1"


@pytest.mark.parametrize("bad", ["a/b", "a|b", "", "/", "|"])
def test_key_rejects_ambiguous_parts(bad):
    with pytest.raises(ValueError):
        rng.key("pos", bad)


def test_key_rejects_bad_types_and_empty():
    with pytest.raises(ValueError):
        rng.key()
    for bad in (None, 1.5, True, b"x"):
        with pytest.raises(TypeError):
            rng.key("pos", bad)


def test_key_no_collisions_between_part_lists():
    lists = [("a", "b"), ("ab",), ("a", "b", "c"), ("a#b",), ("a", "#b"), ("a.b", "c"), ("a", "b.c")]
    keys = [rng.key(*p) for p in lists]
    assert len(set(keys)) == len(keys)


def test_candidate_message_cannot_equal_uniform_message():
    # rank uses "pb2|seed|key|name"; a uniform key cannot contain "|", so no uniform() call can
    # reproduce a candidate's number.
    h = hashlib.blake2s(b"pb2|1|k|alice").digest()
    with pytest.raises(ValueError):
        rng.uniform(1, "k|alice")
    assert rng._to_unit(h) != rng.uniform(1, "k")


# --- roll -----------------------------------------------------------------------------------------

def test_roll_bounds():
    for s in range(1000):
        assert rng.roll(s, K, 0) is False
        assert rng.roll(s, K, -10) is False
        assert rng.roll(s, K, 100) is True
        assert rng.roll(s, K, 250) is True


def test_roll_invalid_percent_is_false():
    for bad in (float("nan"), None, "50", True, False, [50]):
        assert rng.roll(3, K, bad) is False
    assert rng.roll(3, K, float("inf")) is True
    assert rng.roll(3, K, float("-inf")) is False


def test_roll_is_uniform_threshold():
    for s in range(500):
        assert rng.roll(s, K, 37) == (rng.uniform(s, K) < 0.37)


def test_roll_monotone():
    ck = "pos/main/chance/POutfit#0"
    for s in range(5000):
        if rng.roll(s, ck, 30):
            assert rng.roll(s, ck, 50)
        if rng.roll(s, ck, 50):
            assert rng.roll(s, ck, 99.5)


@pytest.mark.parametrize("p", [10, 30, 50, 85])
def test_roll_rate(p):
    n = 20000
    hits = sum(rng.roll(s, "pos/main/chance/PX#0", p) for s in range(n))
    assert abs(hits / n - p / 100) < 0.01


# --- independence ---------------------------------------------------------------------------------

def test_independent_keys_joint_uniform():
    n = 8000
    cells = [0, 0, 0, 0]
    for s in range(n):
        a = rng.uniform(s, "pos/main/pick/PEye#0") < 0.5
        b = rng.uniform(s, "ad/all/saber/tab0/pick/PEye#0") < 0.5
        cells[2 * a + b] += 1
    for c in cells:
        assert abs(c / n - 0.25) < 0.02


def test_independent_rank_picks_pos_vs_ad():
    items = [("blue", 1), ("red", 1)]
    n = 8000
    cells = {}
    for s in range(n):
        p = rng.pick_weighted(s, "pos/main/pick/PEye#0", items)
        a = rng.pick_weighted(s, "ad/all/alice/tab0/pick/PEye#0", items)
        cells[(p, a)] = cells.get((p, a), 0) + 1
    assert len(cells) == 4
    for c in cells.values():
        assert abs(c / n - 0.25) < 0.02


# --- rank_weighted distribution -------------------------------------------------------------------

def test_rank_distribution_1234():
    items = [("a", 1), ("b", 2), ("c", 3), ("d", 4)]
    n = 40000
    counts = dict.fromkeys("abcd", 0)
    for s in range(n):
        counts[rng.pick_weighted(s, K, items)] += 1
    for name, expect in zip("abcd", (0.1, 0.2, 0.3, 0.4)):
        assert abs(counts[name] / n - expect) < 0.01


def test_rank_distribution_equal_weights():
    items = [(f"b{i}", 1) for i in range(5)]
    n = 20000
    counts = {}
    for s in range(n):
        w = rng.pick_weighted(s, K, items)
        counts[w] = counts.get(w, 0) + 1
    assert len(counts) == 5
    for c in counts.values():
        assert abs(c / n - 0.2) < 0.01


def test_rank_fractional_weights():
    items = [("a", 0.5), ("b", 1.5)]
    n = 20000
    a = sum(rng.pick_weighted(s, K, items) == "a" for s in range(n))
    assert abs(a / n - 0.25) < 0.01


def test_rank_returns_permutation_and_is_deterministic():
    items = [(f"n{i}", (i % 4) + 1) for i in range(20)]
    for s in range(200):
        r = rng.rank_weighted(s, K, items)
        assert sorted(r) == sorted(n for n, _ in items)
        assert r == rng.rank_weighted(s, K, items)
        assert r == rng.rank_weighted(s, K, list(reversed(items)))  # input order irrelevant


# --- IIA / stability ------------------------------------------------------------------------------

def test_iia_removing_non_winner_keeps_winner():
    items = [("a", 1), ("b", 2), ("c", 3), ("d", 4), ("e", 1.5)]
    for s in range(5000):
        win = rng.pick_weighted(s, K, items)
        for name, _ in items:
            if name == win:
                continue
            rest = [it for it in items if it[0] != name]
            assert rng.pick_weighted(s, K, rest) == win


def test_removing_keeps_relative_order():
    items = [(f"n{i}", (i % 3) + 1) for i in range(8)]
    for s in range(500):
        full = rng.rank_weighted(s, K, items)
        rest = rng.rank_weighted(s, K, items[1:])
        assert rest == [n for n in full if n != "n0"]


def test_pool_growth_keeps_most_winners():
    pool = [(f"blk{i}", 1 + (i % 5)) for i in range(200)]
    grown = pool + [("newcomer", 3)]
    n = 2000
    same = 0
    for s in range(n):
        old = rng.pick_weighted(s, K, pool)
        new = rng.pick_weighted(s, K, grown)
        assert new in (old, "newcomer")  # only the newcomer can take over
        same += old == new
    assert same / n >= 0.99


def test_deactivating_changes_only_its_own_seeds():
    items = [("a", 1), ("b", 2), ("c", 3), ("d", 4)]
    without_c = [it for it in items if it[0] != "c"]
    for s in range(5000):
        before = rng.pick_weighted(s, K, items)
        after = rng.pick_weighted(s, K, without_c)
        if before != "c":
            assert after == before
        else:
            assert after == rng.rank_weighted(s, K, items)[1]  # redraw = next rank entry


# --- pick_weighted == first of rank_weighted ------------------------------------------------------

@pytest.mark.parametrize("exclude", [(), ("a",), {"a", "c"}, ["d", "b"], frozenset("abcde")])
def test_pick_equals_first_of_rank(exclude):
    items = [("a", 1), ("b", 2), ("c", 3), ("d", 4), ("e", 0.25)]
    for s in range(1500):
        ranked = [n for n in rng.rank_weighted(s, K, items) if n not in set(exclude)]
        assert rng.pick_weighted(s, K, items, exclude=exclude) == (ranked[0] if ranked else None)


def test_pick_accepts_generator_exclude():
    items = [("a", 1), ("b", 1)]
    first = rng.rank_weighted(5, K, items)[0]
    assert rng.pick_weighted(5, K, items, exclude=(n for n in [first])) != first


# --- defensive input handling ---------------------------------------------------------------------

def test_rank_empty():
    assert rng.rank_weighted(1, K, []) == []
    assert rng.pick_weighted(1, K, []) is None


def test_rank_skips_invalid_weights():
    bad = [("z0", 0), ("z1", -1), ("z2", float("nan")), ("z3", float("inf")), ("z4", float("-inf")),
           ("z5", "2"), ("z6", None), ("z7", True)]
    for s in range(200):
        r = rng.rank_weighted(s, K, bad + [("ok", 1), ("ok2", 2)])
        assert sorted(r) == ["ok", "ok2"]
    assert rng.rank_weighted(1, K, bad) == []
    assert rng.pick_weighted(1, K, bad) is None


def test_rank_skips_non_str_names_and_duplicates():
    r = rng.rank_weighted(3, K, [(None, 1), (5, 1), ("a", 1), ("a", 100), ("b", 1)])
    assert sorted(r) == ["a", "b"]
    # duplicate keeps the FIRST weight: same as the list without the second "a"
    for s in range(300):
        assert (rng.rank_weighted(s, K, [("a", 1), ("b", 1), ("a", 100)])
                == rng.rank_weighted(s, K, [("a", 1), ("b", 1)]))


def test_rank_midstate_equals_full_hash():
    items = [("alice", 1), ("bella", 2)]
    scored = dict((n, sc) for sc, n in rng._scored(9, K, items))
    for name, w in items:
        d = hashlib.blake2s(f"pb2|9|{K}|{name}".encode("utf-8")).digest()
        u = rng._to_unit(d)
        assert scored[name] == math.log(-math.log(u)) - math.log(w)


def test_rank_ties_broken_by_name(monkeypatch):
    monkeypatch.setattr(rng, "_to_unit", lambda d: 0.5)
    assert rng.rank_weighted(1, K, [("c", 1), ("a", 1), ("b", 1)]) == ["a", "b", "c"]
    assert rng.pick_weighted(1, K, [("c", 1), ("a", 1), ("b", 1)]) == "a"


# --- golden vectors (contract "PromptBlocks rng: 2"; never update these to make a test pass) -----

def test_golden_vectors():
    assert hashlib.blake2s(b"pb2|0|x").hexdigest()[:16] == "14db7f1ed678659d"
    assert rng.uniform(0, "pos/main/pick/PChar#0") == 0.17493152181972743
    assert rng.uniform(12345, "neg/main/pick/PNeg#0") == 0.2757984397672327
    assert rng.uniform(-1, "") == 0.6057313769664832
    assert rng.uniform(2**40, "ad/all/saber/tab0/pick/PEye#0") == 0.6982213739244951
    assert rng.uniform(7, "pos/main/chance/POutfit#0") == 0.9123098808763661
    assert rng.roll(7, "pos/main/chance/POutfit#0", 30) is False
    assert rng.roll(4, "pos/main/chance/POutfit#0", 30) is True  # u = 0.09990797973460647
    items = [("alice", 1), ("bella", 2), ("cora", 3), ("dana", 4)]
    assert rng.rank_weighted(42, "pos/main/pick/PChar#0", items) == ["dana", "cora", "alice", "bella"]
    assert rng.pick_weighted(42, "pos/main/pick/PChar#0", items, exclude={"dana"}) == "cora"
    subs = [("armor", 1), ("dress", 1), ("swimsuit", 1)]
    assert rng.rank_weighted(0, "pos/main/slotdraw/saber*Outfit#0", subs) == ["swimsuit", "armor", "dress"]
    assert rng.key("pos", "main", "pick", "PChar#0") == "pos/main/pick/PChar#0"


# --- performance smoke ----------------------------------------------------------------------------

def test_rank_200_is_fast():
    items = [(f"blk{i}", 1 + (i % 5)) for i in range(200)]
    rng.rank_weighted(0, K, items)  # warm-up
    runs = 200
    t = time.perf_counter()
    for s in range(runs):
        rng.rank_weighted(s, K, items)
    avg_ms = (time.perf_counter() - t) / runs * 1000
    assert avg_ms < 5.0, f"{avg_ms:.3f} ms per 200-item ranking"
