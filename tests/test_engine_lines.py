"""pb_core.engine.expand_lines: Forge Couple lines, regions and structural blocks (design notes 54.6 / 57,
step 2b; not wired in). Properties over seed ranges plus a few golden vectors. Pure: no data/ folder is touched
(the engine never reads files; the autouse fixture redirects storage anyway)."""

import copy
import random

import pytest

from pb_core import bans as ban_rules
from pb_core import couple, engine, parser, picks, rng, storage

SEEDS = range(200)
NL = couple.couple_separator("\\n")  # Couple's own conversion rule: "\\n" -> new line


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))


def sub(name, text, mode="include", slot=None, **kw):
    return {"name": name, "text": text, "mode": mode, "slot": slot, **kw}


HUG = "2girls, hugging\n%PCharacter, %PEmotion\n%PCharacter, %PEmotion"


def hug_blocks():
    # The measured case of 54.6 (owner's %PPose workflow).
    return {
        "Hug": {"category": "PPose", "text": HUG},
        "Alice": {"category": "PCharacter", "text": "alice", "lora": "<lora:alice:1>",
                  "subs": [sub("dress", "ALICE_DRESS", "include", "Outfit")]},
        "Bella": {"category": "PCharacter", "text": "bella", "subs": [sub("outfit", "BELLA_DRESS", "include", "Outfit")]},
        "happy": {"category": "PEmotion", "text": "smile"},
        "sad": {"category": "PEmotion", "text": "frown"},
        "Swimsuit": {"category": "POutfit", "text": "swimsuit", "slot": "Outfit"},
        "Ninja": {"category": "PRole", "text": "ninja", "bans": ["~happy"]},
        "Sit": {"category": "PSingle", "text": "sitting, %PCharacter"},
        "Duo": {"category": "PTwo", "text": "duo\n%PCharacter"},
        "loop": {"category": "Bad", "text": "~loop"},
    }


def lines_of(st):
    return [line["text"] for line in st["lines"]]


def split_strip(text, sep):
    return [p.strip() for p in text.split(sep)]


def xl(prompt, b, seed, sep=NL, bg="first", **kw):
    return engine.expand_lines(prompt, b, seed, separator=sep, background=bg, **kw)


# --- the measured case ---------------------------------------------------------------------------------------

def test_hug_pose_gives_three_regions_with_independent_picks():
    b = hug_blocks()
    chars = [("Alice", 1), ("Bella", 1)]
    same = 0
    for seed in range(400):
        us, pk = [], []
        text, st = xl("%PPose", b, seed, uses=us, picks=pk)
        assert st["kind"] == "regions" and st["needed"] == 3
        assert [line["role"] for line in st["lines"]] == ["bg", "r0", "r1"]
        assert [line["region"] for line in st["lines"]] == [None, 0, 1]
        assert split_strip(text, "\n") == lines_of(st)
        assert lines_of(st)[0] == "2girls, hugging"
        E = "pos/main/block/Hug#0"
        # block text pieces are keyed by position (owner 2026-12-14, 4.2): line 1 and 2 of Hug's text
        c0 = rng.rank_weighted(seed, E + "/line/1/pick/PCharacter#0", chars)[0]
        c1 = rng.rank_weighted(seed, E + "/line/2/pick/PCharacter#0", chars)[0]
        assert lines_of(st)[1].startswith(c0.lower()) and lines_of(st)[2].startswith(c1.lower())
        same += c0 == c1
        assert pk == [{"kind": "category", "category": "PPose", "block": "Hug", "region": None}]
        assert [(u["block"], u["region"]) for u in us][0] == ("Hug", None)
        assert {u["region"] for u in us if u["block"] in ("Alice", "Bella")} == {0, 1}
    assert 140 < same < 260  # independent lines: about half the seeds pick the same character twice


def test_hug_swimsuit_only_the_last_line_loses_the_outfit():
    b = hug_blocks()
    for seed in SEEDS:
        text, st = xl("~Hug, ~Swimsuit", b, seed, lora=False)
        bg, r0, r1 = lines_of(st)
        assert r1.endswith(", swimsuit") and "DRESS" not in r1
        assert "DRESS" in r0 and "swimsuit" not in r0 and "swimsuit" not in bg
        assert st["lines"][2]["own_occupied"] == {"Outfit": {("Swimsuit", None)}}
        assert st["lines"][1]["own_occupied"] == {}
        assert text == "\n".join(lines_of(st))


def test_per_line_records_occupied_and_forced():
    b = hug_blocks()
    for seed in range(50):
        us = []
        text, st = xl("%PPose", b, seed, uses=us)
        for line in st["lines"]:
            assert all(u["region"] == line["region"] for u in line["uses"])
        assert [u for line in st["lines"] for u in line["uses"]] == us  # text order of the final text
        r0 = st["lines"][1]
        names = [u["block"] for u in r0["uses"]]
        cats = {b[n]["category"]: n for n in reversed(names)}
        assert r0["forced"] == dict(cats, PPose="Hug")  # own line first, then the background line's
        assert st["lines"][0]["forced"] == {"PPose": "Hug"}
        char = names[0]
        assert r0["occupied"] == {} and st["lines"][0]["occupied"] == {}
        assert ("DRESS" in r0["text"]) == (char in ("Alice", "Bella"))


def test_structure_shape():
    b = hug_blocks()
    _, st = xl("%PPose", b, 1)
    assert set(st) == {"kind", "needed", "separator", "background", "lines"}
    assert set(st["lines"][0]) == {"index", "role", "region", "text", "uses", "picks", "trace", "ban_events",
                                   "chance_events", "own_occupied", "occupied", "forced"}
    _, st = xl("~Alice", b, 1)
    assert st["kind"] == "single" and [line["role"] for line in st["lines"]] == ["main"]


# --- breaks: only the active separator, in the template and in block texts (design notes 57) -------------------

def as_sep(blocks, sep):
    """A copy of `blocks` whose block / sub-block new lines are written as " SEP " (same picks: block pieces
    are keyed by position, so the lines are the same as with the new-line versions and a new-line separator)."""
    out = copy.deepcopy(blocks)
    for b in out.values():
        b["text"] = b["text"].replace("\n", f" {sep} ")
        for s in b.get("subs", []):
            s["text"] = s["text"].replace("\n", f" {sep} ")
    return out


@pytest.mark.parametrize("sep", ["COUPLE", "---"])
def test_word_separator_in_blocks_splits_into_the_same_lines(sep):
    b = hug_blocks()
    bs = as_sep(b, sep)
    for seed in SEEDS:
        t_nl, st_nl = xl("%PPose, ~Swimsuit", b, seed)
        t_w, st_w = xl("%PPose, ~Swimsuit", bs, seed, sep=sep)
        assert "\n" not in t_w and t_w.count(sep) == 2 and f" {sep} " in t_w
        assert split_strip(t_w, sep) == lines_of(st_w) == lines_of(st_nl) == split_strip(t_nl, "\n")


def test_newline_separator_block_new_line_is_a_break():
    # Acceptance 2a: Couple's default separator (a new line) -> a new line in a block text breaks.
    b = {"B": {"category": "X", "text": "a\nb"}}
    text, st = xl("~B", b, 0, bg=None)
    assert st["kind"] == "regions" and lines_of(st) == ["a", "b"] and text == "a\nb"
    text, st = xl("x\n~B", b, 0, bg="first")
    assert st["kind"] == "regions" and lines_of(st) == ["x", "a", "b"] and text == "x\na\nb"
    assert engine.couple_lines("a\nb", NL) == 2


@pytest.mark.parametrize("sep", ["COUPLE", "---"])
def test_word_separator_block_new_line_is_plain_text(sep):
    # Acceptance 2b / 2c: a new line in a block text is plain text, written as is, never a break and never
    # translated; the separator typed in a block text breaks and is written as is (no spaces added).
    b = {"B": {"category": "X", "text": "a\nb"}, "W": {"category": "X", "text": f"a {sep} b"},
         "T": {"category": "X", "text": f"a{sep}b"}, "M": {"category": "X", "text": f"m1 {sep} m2\nm3"}}
    for seed in range(5):
        text, st = xl("~B", b, seed, sep=sep, bg=None)
        assert st["kind"] == "single" and len(st["lines"]) == 1 and text == "a\nb" and sep not in text
        text, st = xl("~W", b, seed, sep=sep, bg=None)
        assert st["kind"] == "regions" and lines_of(st) == ["a", "b"] and text == f"a {sep} b"
        text, st = xl("~T", b, seed, sep=sep, bg=None)
        assert st["kind"] == "regions" and lines_of(st) == ["a", "b"] and text == f"a{sep}b"
        text, st = xl(f"q {sep} ~M {sep} r", b, seed, sep=sep)
        assert lines_of(st) == ["q", "m1", "m2\nm3", "r"] and text == f"q {sep} m1 {sep} m2\nm3 {sep} r"
    assert engine.couple_lines("a\nb", sep) == 1 and engine.couple_lines(f"a {sep} b\nc", sep) == 2


def test_separator_is_matched_like_couples_own_split():
    # Couple splits the final text with str.split(separator): a separator inside a longer word splits too.
    b = {"Word": {"category": "W", "text": "a COUPLEY b COUPLE c"}}
    text, st = xl("~Word", b, 0, sep="COUPLE")
    assert lines_of(st) == ["a", "Y b", "c"] == split_strip(text, "COUPLE")
    # A separator inside a ~ / % token is not a break (the token is expanded, so it never reaches Couple).
    b = {"COUPLE": {"category": "Odd", "text": "cx"}, "Ref": {"category": "Odd", "text": "~COUPLE, q"}}
    text, st = xl("~Ref", b, 0, sep="COUPLE", bg=None)
    assert st["kind"] == "single" and text == "cx, q"
    assert engine.couple_lines("~COUPLE, q", "COUPLE") == 1


def test_literal_separator_in_a_block_splits_and_template_newline_does_not():
    b = hug_blocks()
    b["DuoC"] = {"category": "X", "text": "alice COUPLE bella"}
    text, st = xl("~DuoC", b, 0, sep="COUPLE", bg=None)
    assert st["kind"] == "regions" and lines_of(st) == ["alice", "bella"] and text == "alice COUPLE bella"
    bc = as_sep(b, "COUPLE")
    for seed in range(50):
        text, st = xl("a\nb\n%PEmotion", b, seed, sep="COUPLE", bg=None)
        assert st["kind"] == "single" and text == engine.expand("a\nb\n%PEmotion", b, seed)
        text, st = xl("intro\n~Hug", bc, seed, sep="COUPLE")
        assert st["kind"] == "regions" and lines_of(st)[0] == "intro\n2girls, hugging"
        assert split_strip(text, "COUPLE") == lines_of(st)
        # Hug written with new lines: with the COUPLE separator they are plain text -> one line only.
        text, st = xl("intro\n~Hug", b, seed, sep="COUPLE")
        assert st["kind"] == "single" and text == engine.expand("intro\n~Hug", b, seed) and "COUPLE" not in text


# --- new lines in blocks (54.10 finding, accepted again by 57) ------------------------------------------------------

def layout_blocks():
    return {
        "Two": {"category": "Cat", "text": "a\nb"},
        "c1": {"category": "Cat", "text": "c1"},
        "c2": {"category": "Cat", "text": "c2"},
        "Mk": {"category": "CatM", "text": "a COUPLE b"},
        "d1": {"category": "CatM", "text": "d1"},
        "L": {"category": "X", "text": "x1\nx2"},
        "LSub": {"category": "X", "text": "own", "subs": [sub("s", "s1\ns2")]},
        "Y": {"category": "X", "text": "y1 COUPLE y2"},
        "Mixed": {"category": "X", "text": "m1 COUPLE m2\nm3"},
        "P": {"category": "X", "text": "x\n%Pool COUPLE %Pool"},
        "p1": {"category": "Pool", "text": "p1"},
        "p2": {"category": "Pool", "text": "p2"},
        "p3": {"category": "Pool", "text": "p3"},
    }


def test_word_separator_new_line_in_a_block_is_no_break():
    b = layout_blocks()
    used = nl_four = 0
    for seed in range(300):
        us, ev = [], []
        text, st = xl("q COUPLE %Cat COUPLE %Cat", b, seed, sep="COUPLE", uses=us, ban_events=ev)
        assert st["kind"] == "regions" and len(st["lines"]) == 3 and len(text.split("COUPLE")) == 3
        assert not any(e.get("lines") for e in ev)
        assert split_strip(text, "COUPLE") == lines_of(st)
        if any(u["block"] == "Two" for u in us):
            used += 1
            assert "a\nb" in lines_of(st)[1:] and "a\nb" in text
        # Couple's default separator: a block new line is a break (accepted consequence of 57).
        nl_four += len(xl("q\n%Cat\n%Cat", b, seed)[1]["lines"]) == 4
    assert used > 50 and nl_four > 50


def test_word_separator_in_a_block_still_adds_a_line():
    b = layout_blocks()
    seen = 0
    for seed in range(300):
        us = []
        text, st = xl("q COUPLE %CatM COUPLE %CatM", b, seed, sep="COUPLE", uses=us)
        n_mk = sum(u["block"] == "Mk" for u in us)
        assert st["kind"] == "regions" and len(st["lines"]) == 3 + n_mk
        assert split_strip(text, "COUPLE") == lines_of(st)
        if n_mk:
            seen += 1
            assert "a" in lines_of(st) and "b" in lines_of(st)
    assert seen > 50


def test_word_separator_keeps_block_new_lines_as_written():
    b = layout_blocks()
    for seed in range(20):
        ev = []
        text, st = xl("q COUPLE ~L COUPLE r", b, seed, sep="COUPLE", ban_events=ev)
        assert st["kind"] == "regions" and lines_of(st) == ["q", "x1\nx2", "r"] and text == "q COUPLE x1\nx2 COUPLE r"
        assert ev == []
        text, st = xl("q COUPLE ~LSub COUPLE r", b, seed, sep="COUPLE")
        assert lines_of(st) == ["q", "own, s1\ns2", "r"]
    text, st = xl("~Y", b, 0, sep="COUPLE", bg=None)
    assert st["kind"] == "regions" and lines_of(st) == ["y1", "y2"] and text == "y1 COUPLE y2"
    text, st = xl("~Mixed", b, 0, sep="COUPLE", bg=None)
    assert lines_of(st) == ["m1", "m2\nm3"] and text == "m1 COUPLE m2\nm3"
    # New-line separator: the new line breaks, the word is plain text; nothing is rewritten.
    text, st = xl("~Mixed\nt", b, 0, bg=None)
    assert lines_of(st) == ["m1 COUPLE m2", "m3", "t"] and text == "m1 COUPLE m2\nm3\nt"


def test_single_result_and_expand_write_block_texts_as_is():
    b = layout_blocks()
    for seed in range(20):
        for sep in ("COUPLE", "---"):
            text, st = xl("~L, ~Mixed", b, seed, sep=sep, bg="first")
            assert st["kind"] == "single"
            assert text == "x1\nx2, m1 COUPLE m2\nm3" == engine.expand("~L, ~Mixed", b, seed)
        assert xl("~LSub", b, seed, sep="COUPLE", bg=None)[0] == "own, s1\ns2"


def test_block_piece_keys_count_only_real_breaks():
    b = layout_blocks()
    pool = [("p1", 1), ("p2", 1), ("p3", 1)]
    E = "pos/main/block/P#0"
    for seed in range(100):
        # COUPLE separator: the block new line is plain text; COUPLE splits P's text into piece 0 and 1.
        text, st = xl("~P", b, seed, sep="COUPLE", bg=None)
        assert st["kind"] == "regions" and len(st["lines"]) == 2
        c0 = rng.rank_weighted(seed, E + "/line/0/pick/Pool#0", pool)[0]
        c1 = rng.rank_weighted(seed, E + "/line/1/pick/Pool#0", pool)[0]
        assert lines_of(st) == [f"x\n{c0}", c1]
        # New-line separator: the new line is the break (COUPLE is plain text), both %Pool on piece line/1.
        _, st0 = xl("~P", b, seed, bg=None)
        d0 = rng.rank_weighted(seed, E + "/line/1/pick/Pool#0", pool)[0]
        d1 = rng.rank_weighted(seed, E + "/line/1/pick/Pool#1", pool)[0]
        assert lines_of(st0) == ["x", f"{d0} COUPLE {d1}"]


WRITTEN_AS_IS = [
    ("~K", "k1 COUPLE k2"),     # separator word in a block, too few lines: stays as written
    ("~N", "n1\nn2"),           # block new line stays
    ("~D", "d1 --- d2"),
    ("~Ref", "bx, q"),          # the separator spelled inside a block name is a token
]


@pytest.mark.parametrize("prompt,want", WRITTEN_AS_IS)
def test_too_few_lines_and_couple_off_write_block_texts_as_is(prompt, want):
    # Acceptance 2d: nothing is translated, with Couple off (expand) or below Couple's minimum ("single").
    b = hug_blocks()
    b.update({"K": {"category": "Kc", "text": "k1 COUPLE k2"}, "N": {"category": "Kc", "text": "n1\nn2"},
              "D": {"category": "Kc", "text": "d1 --- d2"}, "COUPLE": {"category": "Odd", "text": "bx"},
              "Ref": {"category": "Odd", "text": "~COUPLE, q"}})
    for seed in range(5):
        assert engine.expand(prompt, b, seed) == want
        for sep in ("COUPLE", "---"):
            text, st = xl(prompt, b, seed, sep=sep, bg="first")
            assert st["kind"] == "single" and text == want and st["lines"][0]["text"] == want


def test_no_marker_parameter_any_more():
    # Design notes 57: the "Region marker in blocks" setting and every `marker` argument are gone.
    import inspect
    from pb_core import ad_regions, adetailer, couple_hint, expansion, generate, health, preview
    funcs = [engine.expand, engine.expand_lines, engine.couple_lines, expansion.expand_positive,
             expansion.expand_negative, expansion.ad_text, picks.expand_one, picks.expand_recorded,
             adetailer.resolve_text, adetailer.image_additions, adetailer.all_additions, ad_regions.image_plan,
             ad_regions.build_plans, couple_hint.hint_response, health.report, preview.preview_response,
             preview.couple_switch_step, generate.process, generate.expand_negative_list,
             generate.store_adetailer_additions, generate.store_region_plans, generate.positive_pass]
    for f in funcs:
        params = inspect.signature(f).parameters
        assert "marker" not in params and "region_marker" not in params, f.__qualname__
    with pytest.raises(TypeError):
        engine.expand("x", {}, 0, marker="COUPLE")
    _, st = xl("x", {}, 0)
    assert "marker" not in st


# --- Couple splits the FINAL text itself: the lines must match its split (the bug behind 57) --------------------

def mixed_blocks(sep):
    """fuzz_blocks plus blocks whose texts mix new lines and the separator word."""
    b = fuzz_blocks()
    b.update({
        "Mix": {"category": "PPose", "text": f"mix\n%PCharacter {sep} %PCharacter, %PEmotion"},
        "Lay": {"category": "PCharacter", "text": "lay\nout", "subs": [sub("s", f"s1 {sep} s2\ns3", "random")]},
        "Odd": {"category": "PEmotion", "text": f"o1{sep}o2"},
    })
    return b


@pytest.mark.parametrize("sep", [NL, "COUPLE", "---"])
def test_lines_match_couples_own_split_fuzz(sep):
    # Acceptance 2e: "regions" -> len(text.split(sep)) is the line count; "single" -> below Couple's minimum.
    word = "COUPLE" if sep == NL else sep
    sets = [fuzz_blocks(), mixed_blocks(word)]
    if sep != NL:
        sets += [as_sep(fuzz_blocks(), sep), mixed_blocks(sep), as_sep(mixed_blocks("COUPLE"), sep)]
    kinds = set()
    for b in sets:
        for seed in range(120):
            prompt, bg = fuzz_prompt(seed)
            for template in {prompt, prompt.replace("\n", f" {sep} ")}:
                text, st = xl(template, b, seed, sep=sep, bg=bg)
                kinds.add(st["kind"])
                n = len(text.split(sep))
                if st["kind"] == "regions":
                    assert n == len(st["lines"]) >= st["needed"], (sep, seed, template, text)
                    assert split_strip(text, sep) == lines_of(st)
                else:
                    assert n < st["needed"], (sep, seed, template, text)
                    assert text == engine.expand(template, b, seed)
    assert kinds == {"single", "regions"}


# --- too few lines: single, identical to expand() --------------------------------------------------------------------

@pytest.mark.parametrize("prompt,bg", [("%PSingle", "first"), ("a\nb, %PEmotion", "first"), ("%PTwo", "last"),
                                       ("%PCharacter, ~Ninja, %PEmotion", None), ("", "first")])
def test_fewer_lines_than_couple_needs_is_single_and_identical(prompt, bg):
    b = hug_blocks()
    for seed in SEEDS:
        r1, r2 = {}, {}
        for r in (r1, r2):
            for k in ("trace", "picks", "uses", "ban_events", "chance_events"):
                r[k] = []
        o1, o2 = {}, {}
        want = engine.expand(prompt, b, seed, occupied_out=o1, **r1)
        text, st = xl(prompt, b, seed, bg=bg, occupied_out=o2, **r2)
        assert st["kind"] == "single" and text == want and r1 == r2 and o1 == o2
        assert st["lines"][0]["text"] == want and st["lines"][0]["uses"] == r2["uses"]


def test_two_line_pose_without_background_is_regions():
    b = hug_blocks()
    _, st = xl("%PTwo", b, 0, bg=None)
    assert st["kind"] == "regions" and [line["role"] for line in st["lines"]] == ["r0", "r1"]
    _, st = xl("x\ny", b, 0, bg=None)
    assert st["kind"] == "regions" and lines_of(st) == ["x", "y"]


# --- keys: background flip, editing another line -----------------------------------------------------------------------

def test_background_first_vs_last_keeps_region_picks():
    b = hug_blocks()
    by_role = lambda st: {line["role"]: line["text"] for line in st["lines"]}
    for seed in SEEDS:
        _, first = xl("masterpiece\n%PCharacter, %PEmotion\n%PCharacter, %PEmotion", b, seed, lora=False)
        _, last = xl("%PCharacter, %PEmotion\n%PCharacter, %PEmotion\nmasterpiece", b, seed, bg="last", lora=False)
        f, la = by_role(first), by_role(last)
        assert [line["role"] for line in last["lines"]] == ["r0", "r1", "bg"]
        assert f == la
        # a pose block keys its text lines by POSITION: the same text line keeps its picks on a flip
        _, pf = xl("%PPose", b, seed, lora=False)
        _, pl = xl("%PPose", b, seed, bg="last", lora=False)
        assert [line["role"] for line in pl["lines"]] == ["r0", "r1", "bg"]
        assert lines_of(pf) == lines_of(pl)


def pose3_blocks():
    # Three categories without bans / slots, so only the keys decide the picks.
    b = {"Pose3": {"category": "PPose3", "text": "%PA, x\n%PB, y\n%PC, z"},
         "Wrap3": {"category": "PW", "text": "w", "subs": [sub("lines", "%PA\n%PB\n%PC")]}}
    for cat in ("PA", "PB", "PC"):
        for i in range(5):
            b[f"{cat}{i}"] = {"category": cat, "text": f"{cat.lower()}{i}"}
    return b


def test_block_text_lines_keep_their_picks_when_the_background_flips():
    # 4.2 (owner 2026-12-14): block text pieces are keyed by position, so a pose's text line keeps its
    # pick whether Couple's background line is the first or the last one.
    b = pose3_blocks()
    differs = 0
    for seed in range(300):
        got = {}
        for bg in ("first", "last", None):
            _, st = xl("~Pose3", b, seed, bg=bg, lora=False)
            assert st["kind"] == "regions" and len(st["lines"]) == 3
            got[bg] = [[u["block"] for u in line["uses"] if u["block"] != "Pose3"] for line in st["lines"]]
        assert got["first"] == got["last"] == got[None]
        E = "pos/main/block/Pose3#0"
        for i, cat in enumerate(("PA", "PB", "PC")):
            pool = [(f"{cat}{k}", 1) for k in range(5)]
            assert got["first"][i] == [rng.rank_weighted(seed, f"{E}/line/{i}/pick/{cat}#0", pool)[0]]
        # automatic sub-block text with its own breaks: "{E}/subtext/{S}/line/{i}"
        _, st = xl("~Wrap3", b, seed, bg="last", lora=False)
        E = "pos/main/block/Wrap3#0/subtext/lines"
        for i, cat in enumerate(("PA", "PB", "PC")):
            pool = [(f"{cat}{k}", 1) for k in range(5)]
            want = rng.rank_weighted(seed, f"{E}/line/{i}/pick/{cat}#0", pool)[0]
            assert [u["block"] for u in st["lines"][i]["uses"] if u["block"] != "Wrap3"] == [want]
        differs += len({tuple(x) for x in got["first"]}) > 1
    assert differs > 250


def test_editing_line_r0_does_not_change_r1():
    b = hug_blocks()
    changed_r0 = 0
    for seed in SEEDS:
        _, a = xl("masterpiece\n%PCharacter, %PEmotion\n%PCharacter, %PEmotion", b, seed, lora=False)
        _, c = xl("masterpiece\n%PEmotion, extra, %PCharacter, ~Swimsuit, %PCharacter\n%PCharacter, %PEmotion", b,
                  seed, lora=False)
        assert lines_of(a)[2] == lines_of(c)[2]
        changed_r0 += lines_of(a)[1] != lines_of(c)[1]
    assert changed_r0 > 100


# --- bans / slots between lines (regions.py rules kept) ------------------------------------------------------------------

def test_background_bans_reach_every_region_and_region_bans_stay_inside():
    b = hug_blocks()
    smiles = 0
    for seed in SEEDS:
        text, _ = xl("~Ninja\n%PEmotion\n%PEmotion", b, seed)
        assert "smile" not in text
        text, st = xl("bg\n~Ninja, %PEmotion\n%PEmotion", b, seed)
        assert "smile" not in lines_of(st)[1]
        smiles += "smile" in lines_of(st)[2]
    assert smiles > 50


def test_background_slots_reach_every_region():
    b = hug_blocks()
    for seed in SEEDS:
        _, st = xl("~Swimsuit\n%PCharacter\n%PCharacter", b, seed, lora=False)
        assert "DRESS" not in "".join(lines_of(st)[1:])
        assert st["lines"][1]["occupied"] == {"Outfit": {("Swimsuit", None)}} and st["lines"][1]["own_occupied"] == {}
        _, st = xl("bg\n~Swimsuit, %PCharacter\n%PCharacter", b, seed, lora=False)
        assert "DRESS" not in lines_of(st)[1] and "DRESS" in lines_of(st)[2]


def test_chance_slot_takeover_per_region():
    b = hug_blocks()
    won = 0
    for seed in SEEDS:
        ce = []
        _, st = xl("bg\n%POutfit?50, %PCharacter\n%PCharacter", b, seed, chance_events=ce, lora=False)
        assert "DRESS" in lines_of(st)[2]
        if ce[0]["state"] == "won":
            won += 1
            assert "DRESS" not in lines_of(st)[1] and ce[0]["region"] == 0
    assert 60 < won < 140


def test_structure_cannot_be_silenced_by_its_lines():
    # A candidate that bans the structural block in its scope is skipped (structural immunity).
    b = hug_blocks()
    b["grumpy"] = {"category": "PMood", "text": "grumpy", "bans": ["~Hug"]}
    b["calm"] = {"category": "PMood", "text": "calm"}
    b["Zen"] = {"category": "PZen", "text": "zen", "bans": ["~grumpy"]}
    skipped = 0
    for seed in SEEDS:
        ev = []
        text, st = xl("~Zen, ~Hug, %PMood", b, seed, bg="last", ban_events=ev, lora=False)
        assert len(st["lines"]) == 3 and "grumpy" not in text and lines_of(st)[2].endswith("calm")
        if ev:
            skipped += 1
            assert ev == [{"kind": "kept_out", "by": ["grumpy"], "block": "grumpy", "category": "PMood",
                           "ancestor": "Hug", "region": None}]
    assert skipped > 50


def test_a_line_token_never_adds_lines():
    # In the one-scope solve Zen redraws %PScene away from the two-line Duo2; in the line solve Zen is on
    # another line, so Duo2 would add a line: it is skipped instead (ban event "lines": True).
    b = hug_blocks()
    b["Duo2"] = {"category": "PScene", "text": "duo\nsolo"}
    b["Solo"] = {"category": "PScene", "text": "solo"}
    b["Zen"] = {"category": "PZen", "text": "zen", "bans": ["~Duo2"]}
    rejected = 0
    for seed in SEEDS:
        ev = []
        text, st = xl("~Zen, ~Hug, %PScene", b, seed, bg="last", ban_events=ev, lora=False)
        assert len(st["lines"]) == 3 and lines_of(st)[2].endswith("solo") and "duo" not in text
        if any(e.get("lines") for e in ev):
            rejected += 1
            assert {"kind": "kept_out", "by": ["Duo2"], "block": "Duo2", "category": "PScene", "lines": True,
                    "region": None} in ev
        _, st = xl("~Hug, %PScene", b, seed, bg="last")
        assert len(st["lines"]) in (3, 4)
    assert rejected > 50


def test_silenced_line_stays_as_an_empty_line():
    b = hug_blocks()
    b["Three"] = {"category": "P3", "text": "a\n%PEmotion\nb"}
    text, st = xl("~Three", b, 0, bans={"X": ["%PEmotion"]})
    assert text == "a\n\nb" and lines_of(st) == ["a", "", "b"]


def test_lora_once_at_the_end_of_the_last_line():
    b = hug_blocks()
    b["Bella"]["lora"] = "<lora:bella:1>"
    for seed in SEEDS:
        us = []
        text, st = xl("~Hug,", b, seed, uses=us)
        loras = []
        for u in us:  # order of first use (background line first, then the other lines)
            t = b[u["block"]].get("lora")
            if t and t not in loras:
                loras.append(t)
        for t in loras:
            assert text.count(t) == 1
        if loras:
            assert lines_of(st)[2].endswith(", " + ", ".join(loras))
        assert "<lora" not in "".join(lines_of(st)[:2])
        text, _ = xl("~Hug", b, seed, lora=False)
        assert "<lora" not in text


def test_block_cycle_error():
    b = hug_blocks()
    for prompt in ("~loop", "x\n~loop\ny", "%PPose, ~loop"):
        with pytest.raises(parser.BlockCycleError):
            xl(prompt, b, 0)


def test_bad_arguments():
    b = hug_blocks()
    with pytest.raises(ValueError):
        xl("x", b, 0, sep="")
    with pytest.raises(ValueError):
        xl("x", b, 0, bg="middle")
    with pytest.raises(TypeError):
        xl("x", b, "0")


# --- fuzz: Pin invariance, line count, ban scopes ---------------------------------------------------------------------

def fuzz_blocks():
    b = hug_blocks()
    b.update({
        "Kiss": {"category": "PPose", "text": "kiss\n%PCharacter, %PEmotion?50\n%PCharacter, ~Swimsuit"},
        "Sit": {"category": "PPose", "text": "sitting, %PCharacter"},
        "Duo": {"category": "PPose", "text": "duo\n%PCharacter", "bans": ["~Ninja"]},
        "Kindred": {"category": "PCharacter", "text": "kindred", "bans": ["~Kiss", "%PEmotion"]},
        "angry": {"category": "PEmotion", "text": "angry", "bans": ["~Swimsuit"]},
        "Maid": {"category": "POutfit", "text": "maid", "slot": "Outfit", "lora": "<lora:maid:1>"},
        "Wrap": {"category": "PWrap", "text": "wrap, %PPose", "subs": [sub("r", "extra, %PEmotion", "random")]},
    })
    return b


FUZZ_TOKENS = ["%PPose", "~Hug", "%PCharacter", "%PEmotion", "%POutfit?50", "~Swimsuit", "~Ninja", "%PEmotion?50",
               "~Alice", "%PWrap", "~Kindred", "%POutfit"]


def fuzz_prompt(seed):
    r = random.Random(seed * 7919)
    lines = []
    for i in range(r.choice([1, 1, 1, 2, 3])):
        toks = [f"tag{i}"] + [r.choice(FUZZ_TOKENS) for _ in range(r.randint(0, 3))]
        r.shuffle(toks)
        lines.append(", ".join(toks))
    return "\n".join(lines), r.choice(["first", "last", None])


def assert_line_scopes_respected(st, b):
    bg = [u["block"] for line in st["lines"] if line["role"] == "bg" for u in line["uses"]]
    for line in st["lines"]:
        names = [u["block"] for u in line["uses"]]
        banners = names + (bg if line["role"] != "bg" else [])
        for a in banners:
            for c in names:
                assert not (a != c and ban_rules.covers(ban_rules.block_bans(b[a]), c, b[c])), (a, c, line)


def test_pin_invariance_with_structural_poses():
    b = fuzz_blocks()
    replaced = kinds = 0
    seen = set()
    for seed in range(300):
        prompt, bg = fuzz_prompt(seed)
        pk = []
        text, st = xl(prompt, b, seed, bg=bg, picks=pk)
        pinned, n = picks.pin_prompt(prompt, pk, b)
        replaced += n
        text2, st2 = xl(pinned, b, seed, bg=bg)
        assert text2 == text and lines_of(st2) == lines_of(st), (seed, prompt, pinned)
        seen.add(st["kind"])
        if st["kind"] == "regions":
            kinds += 1
            assert len(text.split("\n")) == len(st["lines"])
            assert split_strip(text, "\n") == lines_of(st)
            assert len(st["lines"]) >= st["needed"]
            assert_line_scopes_respected(st, b)
        else:
            assert text == engine.expand(prompt, b, seed)
    assert seen == {"single", "regions"} and kinds > 60 and replaced > 150


def test_structural_block_slotted_sub_is_chosen_per_line_and_pin_invariant():
    # Found by a stress run: a structural block's slotted sub-block was frozen from the one-scope solve.
    # Now it is chosen from the slots of the line its text lands on (HugM's last line), like any block.
    b = fuzz_blocks()
    b["HugM"] = {"category": "PPoseM", "text": "hm\n%PCharacter\n%PCharacter, %PEmotion?30",
                 "subs": [sub("o", "x, ~Swimsuit", "include", "Outfit")]}
    for seed in SEEDS:
        for bg in ("first", "last", None):
            prompt = "t0, %POutfit?50, ~HugM\nt1"
            pk = []
            text, st = xl(prompt, b, seed, bg=bg, picks=pk, lora=False)
            assert st["kind"] == "regions" and len(st["lines"]) == 4
            # a won %POutfit?50 takes Outfit on line 0; that reaches line 2 only when line 0 is the background
            blocked = bg == "first" and bool(st["lines"][0]["own_occupied"])
            assert ("x" in lines_of(st)[2].split(", ")) != blocked  # (angry on that line bans ~Swimsuit)
            pinned, _ = picks.pin_prompt(prompt, pk, b)
            assert xl(pinned, b, seed, bg=bg, lora=False)[0] == text
    # Swimsuit takes Outfit on HugM's first line; the sub-block lands on HugM's last line: it is chosen
    # there unless the first line is the background line (whose slots reach every line).
    b["HugM"]["text"] = "hm, ~Swimsuit\n%PCharacter\n%PCharacter"
    for seed in range(50):
        _, st = xl("~HugM", b, seed, bg="last", lora=False)
        assert lines_of(st)[0] == "hm, swimsuit" and lines_of(st)[2].endswith(", x, swimsuit")
        _, st = xl("~HugM", b, seed, bg="first", lora=False)
        assert lines_of(st)[0] == "hm, swimsuit" and "x, swimsuit" not in lines_of(st)[2]


@pytest.mark.parametrize("sep", ["COUPLE", "---"])
def test_couple_word_separator_matches_newline_lines_fuzz(sep):
    # Blocks and template written with the word instead of new lines give the same lines (position keys).
    b = fuzz_blocks()
    bw = as_sep(b, sep)
    for seed in range(150):
        prompt, bg = fuzz_prompt(seed)
        prompt_c = prompt.replace("\n", f" {sep} ")
        t1, st1 = xl(prompt, b, seed, bg=bg)
        t2, st2 = xl(prompt_c, bw, seed, sep=sep, bg=bg)
        assert st1["kind"] == st2["kind"]
        if st1["kind"] == "regions":
            assert split_strip(t2, sep) == lines_of(st2) == lines_of(st1)


def test_deterministic_and_input_not_modified():
    b = fuzz_blocks()
    before = copy.deepcopy(b)
    for seed in range(40):
        prompt, bg = fuzz_prompt(seed)
        assert xl(prompt, b, seed, bg=bg) == xl(prompt, b, seed, bg=bg)
    assert b == before


# --- golden vectors (rng: 2 contract for lines) -----------------------------------------------------------------------

GOLDEN = [
    ("%PPose", 0, "\n", "first",
     ("kiss\nalice, ALICE_DRESS\nbella, swimsuit, <lora:alice:1>", "regions")),
    ("~Hug, ~Swimsuit", 1, "COUPLE", "first",
     ("2girls, hugging COUPLE alice, ALICE_DRESS, smile COUPLE kindred, swimsuit, <lora:alice:1>", "regions")),
    ("masterpiece\n%PCharacter, %PEmotion\n%PCharacter, %PEmotion", 2, "\n", "first",
     ("masterpiece\nkindred\nbella, BELLA_DRESS, angry", "regions")),
    ("~Zen, ~Hug, %PMood", 3, "\n", "last",
     ("zen, 2girls, hugging\nkindred\nkindred, calm", "regions")),
    ("%PWrap, %PEmotion", 4, "\n", None,
     ("wrap, kiss\nalice, ALICE_DRESS\nbella, swimsuit, extra, smile, smile, <lora:alice:1>", "regions")),
    ("~Sit, %PEmotion", 5, "\n", "first", ('sitting, alice, ALICE_DRESS, <lora:alice:1>, angry', "single")),
]


def golden_blocks():
    b = fuzz_blocks()
    b["grumpy"] = {"category": "PMood", "text": "grumpy", "bans": ["~Hug"]}
    b["calm"] = {"category": "PMood", "text": "calm"}
    b["Zen"] = {"category": "PZen", "text": "zen", "bans": ["~grumpy"]}
    return b


@pytest.mark.parametrize("i", range(len(GOLDEN)))
def test_golden_vectors(i):
    prompt, seed, sep, bg, want = GOLDEN[i]
    # Design notes 57: with a word separator the blocks carry that word instead of new lines (as_sep); the
    # picks are unchanged because block pieces are keyed by position.
    b = golden_blocks() if sep == "\n" else as_sep(golden_blocks(), sep)
    text, st = xl(prompt, b, seed, sep=sep, bg=bg)
    assert (text, st["kind"]) == want
