"""pb_core.expansion (design notes 54.11 step 3a) and the engine API it needs: scope parts, first_uses,
decisions_out. Pure: no data/ folder is touched (the autouse fixture redirects storage anyway)."""

import pytest

from pb_core import engine, expansion, parser, rng, storage

N = 1000


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def big_category(n=10):
    return {f"b{i}": {"category": "C", "text": f"b{i}"} for i in range(n)}


def sub(name, text, mode="include", slot=None, **kw):
    return {"name": name, "text": text, "mode": mode, "slot": slot, **kw}


def pos(prompt, blocks, s):
    return expansion.expand_positive(prompt, blocks, s).text


def neg(prompt, blocks, s):
    return expansion.expand_negative(prompt, blocks, s)[0]


def ad(prompt, blocks, s, block="Alice", tab=0, region=None):
    return expansion.ad_text(prompt, blocks, s, block=block, tab=tab, region=region, forced=None, occupied=None,
                             bans=None)


def same_count(f, g):
    return sum(f(s) == g(s) for s in range(N))


# --- scopes: pos / neg / ad independent (pair counts, expected ~N/10 with 10 equal blocks) -------------------

def test_pos_neg_ad_scopes_are_independent():
    b = big_category()
    assert same_count(lambda s: pos("%C", b, s), lambda s: neg("%C", b, s)) < 200
    assert same_count(lambda s: pos("%C", b, s), lambda s: ad("%C", b, s)) < 200
    assert same_count(lambda s: neg("%C", b, s), lambda s: ad("%C", b, s)) < 200


def test_ad_keys_differ_per_block_tab_and_region():
    b = big_category()
    base = lambda s: ad("%C", b, s, block="Alice", tab=0)  # noqa: E731
    assert same_count(base, lambda s: ad("%C", b, s, block="Bella", tab=0)) < 200
    assert same_count(base, lambda s: ad("%C", b, s, block="Alice", tab=1)) < 200
    assert same_count(base, lambda s: ad("%C", b, s, block="Alice", tab=0, region=0)) < 200
    assert same_count(lambda s: ad("%C", b, s, region=0), lambda s: ad("%C", b, s, region=1)) < 200


def test_scopes_match_engine_keys():
    b = big_category()
    for s in range(50):
        assert pos("%C", b, s) == engine.expand("%C", b, s)
        assert pos("%C", b, s) == engine.expand("%C", b, s, scope=("pos", "main"))
        assert neg("%C", b, s) == engine.expand("%C", b, s, lora=False, domain="neg")
        assert ad("%C", b, s, block="Alice", tab=2, region=3) == engine.expand(
            "%C", b, s, scope=("ad", "r3", "Alice", "tab2"), lora=False, nested_chance=True)
        assert ad("%C", b, s, block="Alice", tab=2) == engine.expand(
            "%C", b, s, scope=("ad", "all", "Alice", "tab2"), lora=False, nested_chance=True)
    assert expansion.ad_scope("Alice", 1) == ("ad", "all", "Alice", "tab1")
    assert expansion.ad_scope("Alice", 1, 0) == ("ad", "r0", "Alice", "tab1")


def test_negative_has_no_lora_and_returns_ban_events():
    b = {"A": {"category": "X", "text": "a", "lora": "<lora:a:1>", "bans": ["~B"]},
         "B": {"category": "X", "text": "b"}}
    text, events = expansion.expand_negative("~A, ~B", b, 0)
    assert text == "a"
    assert events and events[0]["kind"] == "silenced"
    assert expansion.expand_positive("~A", b, 0).text == "a, <lora:a:1>"


def test_ad_text_is_stripped_forced_and_without_lora():
    b = dict(big_category(), Alice={"category": "PChar", "text": "alice", "lora": "<lora:x:1>"})
    for s in range(20):
        assert ad("  ~Alice, %C ", b, s) == ad("~Alice, %C", b, s)
        assert "<lora" not in ad("~Alice", b, s)
        assert expansion.ad_text("%C", b, s, block="Alice", tab=0, forced={"C": "b7"}, occupied=None,
                                 bans=None) == "b7"


def test_ad_text_applies_image_bans_and_nested_chance():
    b = {"A": {"category": "X", "text": "a"}, "Z": {"category": "Y", "text": "z", "slot": "S"}}
    ev = []
    out = expansion.ad_text("~A, x", b, 0, block="A", tab=0, forced=None, occupied=None, bans={"Q": ["~A"]},
                            ban_events=ev)
    assert out == "x" and ev
    # nested_chance: a ?100 token in an AD text never checks the (inherited) occupied slot
    assert expansion.ad_text("%Y?100", b, 0, block="A", tab=0, forced=None, occupied={"S"}, bans=None) == "z"


# --- scope argument validation (engine) -----------------------------------------------------------------------

def test_scope_and_domain_together_is_an_error():
    b = big_category()
    with pytest.raises(ValueError):
        engine.expand("%C", b, 0, scope=("pos", "main"), domain="pos")
    with pytest.raises(ValueError):
        engine.expand("%C", b, 0, scope=("pos", "main"), region="main")
    with pytest.raises(ValueError):
        engine.expand_lines("%C", b, 0, separator="\n", background=None, scope=("pos",), domain="pos")


def test_scope_parts_are_validated():
    b = big_category()
    with pytest.raises(ValueError):
        engine.expand("%C", b, 0, scope=("ad", "all", "a/b", "tab0"))
    with pytest.raises(ValueError):
        engine.expand("%C", b, 0, scope=("ad", ""))
    with pytest.raises(TypeError):
        engine.expand("%C", b, 0, scope="pos/main")
    with pytest.raises(TypeError):
        engine.expand("%C", b, 0, scope=())


def test_domain_region_short_form_equals_scope():
    b = big_category()
    for s in range(30):
        assert engine.expand("%C", b, s, domain="neg") == engine.expand("%C", b, s, scope=("neg", "main"))
        assert engine.expand("%C", b, s, region="r0") == engine.expand("%C", b, s, scope=("pos", "r0"))
        assert engine.expand("%C", b, s, domain="x", region="y") == engine.expand("%C", b, s, scope=["x", "y"])


def test_expand_lines_scope_is_the_domain_part():
    b = big_category()
    prompt = "bg\n%C\n%C"
    for s in range(30):
        default = engine.expand_lines(prompt, b, s, separator="\n", background="first")[0]
        assert engine.expand_lines(prompt, b, s, separator="\n", background="first", scope=("pos",))[0] == default
        assert engine.expand_lines(prompt, b, s, separator="\n", background="first", domain="pos")[0] == default
    # a template line keyed "{parts}/{role}": line r0 of domain ("pos",) uses the key "pos/r0"
    for s in range(30):
        line = engine.expand_lines(prompt, b, s, separator="\n", background="first")[1]["lines"][1]["text"]
        assert line == engine.expand("%C", b, s, scope=("pos", "r0"))
    # a multi-part domain changes the keys
    diff = sum(engine.expand_lines(prompt, b, s, separator="\n", background="first", scope=("ad", "x"))[0]
               != engine.expand_lines(prompt, b, s, separator="\n", background="first")[0] for s in range(200))
    assert diff > 100


def test_expand_positive_with_couple_uses_expand_lines():
    b = big_category()
    prompt = "bg\n%C\n%C"
    couple = {"separator": "\n", "background": "first"}
    for s in range(20):
        r = expansion.expand_positive(prompt, b, s, couple=couple)
        want_pk, want_us = [], []
        text, structure = engine.expand_lines(prompt, b, s, separator="\n", background="first", picks=want_pk,
                                              uses=want_us)
        assert r.text == text and r.structure == structure
        assert r.picks == want_pk and r.uses == want_us
        assert r.structure["kind"] == "regions"
    assert expansion.expand_positive("%C", b, 0).structure is None
    with pytest.raises(ValueError):
        expansion.expand_positive(prompt, b, 0, couple=couple, occupied={"S"})


def test_expand_positive_records_and_occupied_out():
    b = {"Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit", "lora": "<lora:m:1>"},
         "Swim": {"category": "POutfit", "text": "swim", "slot": "Outfit"},
         "Alice": {"category": "PChar", "text": "alice", "subs": [sub("d", "DRESS", "random", None, chance=50)]},
         "A": {"category": "X", "text": "a", "bans": ["~Swim"]}}
    for s in range(30):
        r = expansion.expand_positive("~A, %POutfit, ~Alice, %POutfit?50", b, s)
        pk, tr, us, ev, ce, occ = [], [], [], [], [], {}
        text = engine.expand("~A, %POutfit, ~Alice, %POutfit?50", b, s, picks=pk, trace=tr, uses=us,
                             ban_events=ev, chance_events=ce, occupied_out=occ)
        assert (r.text, r.picks, r.trace, r.uses, r.ban_events, r.chance_events, r.occupied) == \
            (text, pk, tr, us, ev, ce, occ)
        assert r.occupied == {"Outfit": {("Maid", None)}}


def test_couple_off_block_texts_are_written_as_is():
    # Design notes 57 (acceptance 2d): no marker, nothing translated on the Couple-off path.
    b = {"P": {"category": "X", "text": "a COUPLE b"}, "Q": {"category": "X", "text": "a\nb"},
         "R": {"category": "X", "text": "a --- b"}}
    kw = dict(block="P", tab=0, forced=None, occupied=None, bans=None)
    for name, want in (("P", "a COUPLE b"), ("Q", "a\nb"), ("R", "a --- b")):
        assert engine.expand(f"~{name}", b, 0) == want
        assert expansion.expand_positive(f"~{name}", b, 0).text == want
        assert expansion.expand_negative(f"~{name}", b, 0)[0] == want
        assert expansion.ad_text(f"~{name}", b, 0, **kw) == want
    with pytest.raises(TypeError):
        expansion.expand_positive("~P", b, 0, marker="COUPLE")


# --- inherited occupied ----------------------------------------------------------------------------------------

def test_inherited_occupied_steers_slotted_subs():
    b = {"Alice": {"category": "PChar", "text": "alice", "subs": [sub("dress", "DRESS", "include", "Outfit"),
                                                                    sub("hat", "HAT", "include", "Head")]}}
    assert pos("~Alice", b, 0) == "alice, DRESS, HAT"
    assert expansion.expand_positive("~Alice", b, 0, occupied={"Outfit"}).text == "alice, HAT"
    assert expansion.ad_text("~Alice", b, 0, block="Alice", tab=0, forced=None, occupied={"Outfit": {("Maid", None)}},
                             bans=None) == "alice, HAT"
    # the block's own occupation does not take its own sub-blocks away (own-slot exception)
    assert expansion.ad_text("~Alice", b, 0, block="Alice", tab=0, forced=None,
                             occupied={"Outfit": {("Alice", None)}}, bans=None) == "alice, DRESS, HAT"


# --- first_uses ------------------------------------------------------------------------------------------------

def test_first_uses_follows_text_order_including_block_uses():
    b = dict(big_category(), Alice={"category": "PChar", "text": "alice"},
             Bella={"category": "PChar", "text": "bella"}, Pose={"category": "PPose", "text": "pose, ~Bella"})
    for s in range(20):
        r = expansion.expand_positive("~Alice, %PChar, ~Bella", b, s)
        assert engine.first_uses(b, r.uses)["PChar"] == "Alice"
        r = expansion.expand_positive("~Pose, ~Alice, %C", b, s)
        fu = engine.first_uses(b, r.uses)
        assert fu["PChar"] == "Bella" and fu["PPose"] == "Pose"
        assert fu["C"] == r.picks[0]["block"]
    # several lists: earlier lists win
    assert engine.first_uses(b, [{"block": "Bella"}], [{"block": "Alice"}]) == {"PChar": "Bella"}
    assert engine.first_uses(b, None, [{"block": "nope"}, "junk", {"block": "Alice"}]) == {"PChar": "Alice"}
    assert engine._first_uses is engine.first_uses


# --- check() ---------------------------------------------------------------------------------------------------

def test_check_equals_engine_seed0_without_bans():
    b = dict(big_category(), A={"category": "X", "text": "a, %C?30", "bans": ["~b1"], "lora": "<lora:a:1>"},
             loop={"category": "Bad", "text": "~loop"})
    for text in ("~A", "%C, ~b1, ~A", "%C?0, x"):
        assert expansion.check(text, b) == engine.expand(text, b, 0, apply_bans=False)
        assert expansion.check(text, b, lora=False) == engine.expand(text, b, 0, apply_bans=False, lora=False)
    with pytest.raises(parser.BlockCycleError):
        expansion.check("~loop", b)


# --- decisions_out ---------------------------------------------------------------------------------------------

def test_decisions_false_for_fixed_blocks_only():
    b = {"A": {"category": "X", "text": "a, ~B", "subs": [sub("s", "S")]}, "B": {"category": "Y", "text": "b"},
         "One": {"category": "Solo", "text": "one"}}
    d = {}
    expansion.check("~A, ~B, ~A.s, %Solo", b, decisions_out=d)
    assert d == {"decided": False, "keys": []}
    out = []
    engine.expand("~A, ~B", b, 5, decisions_out=out)
    assert out == []


def test_decisions_true_with_two_block_category():
    b = {"A": {"category": "X", "text": "a"}, "B": {"category": "X", "text": "b"}}
    d = {}
    expansion.check("%X", b, decisions_out=d)
    assert d["decided"] is True and d["keys"] == ["pos/main/pick/X#0"]
    # forced pick: no decision
    d = {}
    engine.expand("%X", b, 0, forced={"X": "A"}, decisions_out=d)
    assert d["decided"] is False


def test_decisions_cover_every_draw_kind():
    b = {"A": {"category": "X", "text": "a"},
         "R": {"category": "Y", "text": "r", "subs": [sub("r1", "R1", "random")]},
         "R100": {"category": "Y2", "text": "r", "subs": [sub("r1", "R1", "random", chance=100)]},
         "S": {"category": "Z", "text": "s", "subs": [sub("x", "X", "include", "Sl"), sub("y", "Y", "include", "Sl")]}}

    def keys(text, **kw):
        out = []
        engine.expand(text, b, 0, decisions_out=out, **kw)
        return out

    assert keys("%X?50") == ["pos/main/chance/X#0"]          # one-block pool: only the roll
    assert keys("%X?100") == []
    assert keys("~R") == ["pos/main/block/R#0/sub_roll/r1"]
    assert keys("~R100") == []
    assert keys("~S") == ["pos/main/block/S#0/sub_slot/Sl"]
    assert keys("~S*Sl") == ["pos/main/slotdraw/S*Sl#0"]
    assert keys("%X?50", apply_bans=False) == []             # no roll without bans (health / cycle checks)


def test_no_decision_means_seed_independent():
    b = {"A": {"category": "X", "text": "a, ~B, %Solo?100"}, "B": {"category": "Y", "text": "b"},
         "One": {"category": "Solo", "text": "one", "slot": "S"}}
    d = {}
    first = engine.expand("~A, %Solo", b, 0, decisions_out=d)
    assert not d["decided"]
    assert all(engine.expand("~A, %Solo", b, s) == first for s in range(50))


def test_decisions_out_with_expand_lines():
    b = big_category()
    d = {}
    engine.expand_lines("bg\nx\ny", b, 0, separator="\n", background="first", decisions_out=d)
    assert d == {"decided": False, "keys": []}
    d = {}
    engine.expand_lines("bg\n%C\ny", b, 0, separator="\n", background="first", decisions_out=d)
    assert d["decided"] and d["keys"] == [rng.key("pos", "r0", "pick", "C#0")]
