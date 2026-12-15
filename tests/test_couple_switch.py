"""Per-block Forge Couple switch (design notes section 56 / 56.1, step 1): the "couple" block field,
couple.py's raw panel reader / script args rewrite, and couple_switch.decide(). Pure: no data/ folder."""

import json

import pytest

from pb_core import api, couple, couple_switch as cs, engine, expansion, formsave, storage, subrows, subs

NL = couple.couple_separator("\\n")


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "blocks.json"))
    monkeypatch.setattr(storage, "THUMB_DIR", str(tmp_path / "thumbs"))
    monkeypatch.setattr(storage, "BACKUP_DIR", str(tmp_path / "backups"), raising=False)


ON_H = {"enable": True, "direction": "horizontal", "background": None, "background_weight": 0.5}
ON_V = {"enable": True, "direction": "vertical", "background": "first", "background_weight": 0.3}
OFF = {"enable": False}


# ---- data field ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    (None, None),
    ({"enable": False}, OFF),
    ({"enable": False, "direction": "bogus"}, OFF),
    (ON_H, ON_H),
    (ON_V, ON_V),
    ({"enable": True}, ON_H),  # hand-edited On: Couple's defaults
    ({"enable": True, "background": "last", "background_weight": 1}, {**ON_H, "background": "last",
                                                                       "background_weight": 1.0}),
    ({"enable": True, "background_weight": 0.30000000000000004}, {**ON_H, "background_weight": 0.3}),
])
def test_normalize_valid(value, expected):
    assert cs.normalize_couple(value) == expected


@pytest.mark.parametrize("value", [
    "on", 1, [], {}, {"enable": "true"}, {"enable": 1}, {"mode": "on"},
    {"enable": True, "direction": "Horizontal"}, {"enable": True, "direction": "diagonal"},
    {"enable": True, "background": "First Line"}, {"enable": True, "background": "none"},
    {"enable": True, "background_weight": 0}, {"enable": True, "background_weight": 1.5},
    {"enable": True, "background_weight": "0.5"}, {"enable": True, "background_weight": True},
    {"enable": True, "background_weight": float("nan")},
])
def test_normalize_broken_is_leave_and_never_raises(value):
    assert cs.normalize_couple(value) is None
    assert cs.broken({"text": "x", "couple": value})


def test_block_helpers():
    assert cs.block_couple({"text": "x"}) is None and not cs.broken({"text": "x"})
    assert cs.block_couple(None) is None
    b = {"category": "P", "text": "x"}
    on = cs.set_block_couple(b, {"enable": True})
    assert on == {**b, "couple": ON_H} and b == {"category": "P", "text": "x"}
    assert cs.set_block_couple(on, None) == b
    assert cs.set_block_couple(on, {"enable": "x"}) == b  # unreadable -> Leave (key dropped)
    assert cs.set_block_couple(b, OFF)["couple"] == OFF


def test_problem_for_save():
    assert cs.problem(None) is None and cs.problem(OFF) is None and cs.problem(ON_V) is None
    assert "object" in cs.problem("on")
    assert "enable" in cs.problem({})
    assert "direction" in cs.problem({"enable": True, "direction": "up"})
    assert "Global Effect" in cs.problem({"enable": True, "background": "middle"})
    assert "0.1 to 1.0" in cs.problem({"enable": True, "background_weight": 2})


@pytest.mark.parametrize("value", [None, OFF, ON_H, ON_V, {**ON_H, "background": "last", "background_weight": 1.0}])
def test_form_round_trip(value):
    mode, d, b, w = cs.to_form(value)
    assert mode in cs.MODES and d in cs.DIRECTION_CHOICES and b in cs.BACKGROUND_CHOICES
    assert cs.from_form(mode, d, b, w) == (value, None)


def test_form_values():
    assert cs.to_form(None) == ("Leave", "Horizontal", "None", 0.5)
    assert cs.to_form(OFF) == ("Off", "Horizontal", "None", 0.5)
    assert cs.to_form(ON_V) == ("On", "Vertical", "First Line", 0.3)
    # hidden On fields are ignored for Leave / Off, even when broken
    assert cs.from_form("Leave", None, "junk", "x") == (None, None)
    assert cs.from_form("Off", None, "junk", "x") == (OFF, None)
    assert cs.from_form("On", "Vertical", "Last Line", "0.7") == (
        {"enable": True, "direction": "vertical", "background": "last", "background_weight": 0.7}, None)
    for args in (("Maybe", "Horizontal", "None", 0.5), ("On", "horizontal", "None", 0.5),
                 ("On", "Horizontal", "First", 0.5), ("On", "Horizontal", "None", 0.0),
                 ("On", "Horizontal", "None", "abc")):
        value, err = cs.from_form(*args)
        assert value is None and err


def test_label():
    assert cs.label(None) == "Leave" and cs.label(OFF) == "Off"
    assert cs.label(ON_V) == "On (Vertical, First Line, 0.3)"


# ---- storage / save / API / rename / duplicate paths ---------------------------------------------------------

OLD_JSON = {"version": 1, "blocks": {"saber": {"category": "PChar", "text": "1girl, saber"},
                                       "run": {"category": "PPose", "text": "running, ~saber"}}}


def test_old_json_loads_unchanged():
    with open(storage.DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(OLD_JSON, f)
    blocks = storage.load_blocks()
    assert blocks == OLD_JSON["blocks"]
    assert all(cs.block_couple(b) is None for b in blocks.values())
    body = api.blocks_response(blocks, thumb_mtime=lambda n: None)
    assert all("couple" not in b for b in body["blocks"].values())


def test_field_saved_and_loaded():
    blocks = {"duo": cs.set_block_couple({"category": "PPose", "text": "a\nb"}, ON_V),
              "solo": cs.set_block_couple({"category": "PPose", "text": "a"}, None)}
    storage.save_blocks(blocks)
    with open(storage.DATA_FILE, encoding="utf-8") as f:
        raw = json.load(f)["blocks"]
    assert raw["duo"]["couple"] == ON_V and "couple" not in raw["solo"]
    assert storage.load_blocks() == blocks


def test_api_shows_normalised_setting():
    blocks = {"a": {"category": "P", "text": "x", "couple": {"enable": True}},
              "b": {"category": "P", "text": "y", "couple": {"enable": False, "junk": 1}},
              "c": {"category": "P", "text": "z", "couple": "broken"},
              "d": {"category": "P", "text": "w"}}
    out = api.blocks_response(blocks, thumb_mtime=lambda n: None)["blocks"]
    assert out["a"]["couple"] == ON_H
    assert out["b"]["couple"] == OFF
    assert "couple" not in out["c"] and "couple" not in out["d"]


def test_form_save_keeps_field():
    blocks = {"duo": {"category": "PPose", "text": "2girls\n%PChar", "couple": ON_V}}
    values = subrows.form_values(subrows.block_form(blocks, "duo"), with_chance=True)
    plan = formsave.plan_form_save(blocks, values, "duo")
    assert plan["error"] is None and plan["blocks"]["duo"]["couple"] == ON_V


def test_rename_keeps_field():
    # ui/tools.on_rename: blocks[new] = blocks.pop(old), then subs.rename_block_refs.
    blocks = {"duo": {"category": "PPose", "text": "a\nb", "couple": ON_V},
              "user": {"category": "X", "text": "~duo", "couple": OFF}}
    blocks["pair"] = blocks.pop("duo")
    new, updated = subs.rename_block_refs(blocks, "duo", "pair")
    assert new["pair"]["couple"] == ON_V and new["user"]["couple"] == OFF
    assert new["user"]["text"] == "~pair" and updated == ["user"]


def test_rename_category_keeps_field():
    from pb_core import bulk
    blocks = {"duo": {"category": "PPose", "text": "a\nb", "couple": ON_V}}
    new = bulk.rename_category(blocks, "PPose", "PPoseCouple")
    new = new[0] if isinstance(new, tuple) else new
    assert new["duo"]["couple"] == ON_V


# ---- couple.py: raw panel reader and args rewrite ---------------------------------------------------------

def panel_args(enable=False, mode="Basic", sep="", direction="Horizontal", bg="None", weight=0.5,
               parser="{ }", use_tile=None, disable_hr=True):
    return [enable, disable_hr, mode, sep, direction, bg, weight, [], parser, False, True,
            use_tile, None, None, None, None, None]


def test_parse_panel_args_reads_disabled_panel():
    r = couple.parse_panel_args(panel_args(enable=False, sep="COUPLE", direction="Vertical", bg="Last Line",
                                           weight=0.7, parser="< >"))
    assert r.reason is None and not r.warn
    assert r.panel == {"enable": False, "disable_hr": True, "mode": "Basic", "separator": "COUPLE",
                       "separator_raw": "COUPLE", "direction": "vertical", "background": "last",
                       "background_weight": 0.7, "common_parser": "< >", "use_tile": False}
    # the existing reader is unchanged: disabled -> no settings
    assert couple.parse_args(panel_args(enable=False)).settings is None
    p = couple.parse_panel_args(panel_args(sep="\\n", use_tile=True, parser="weird")).panel
    assert p["separator"] == "\n" and p["use_tile"] is True and p["common_parser"] == "off"
    assert couple.parse_panel_args(panel_args(sep="  ")).panel["separator"] == "\n"


@pytest.mark.parametrize("args", [None, "x", [True] * 5, panel_args(mode="Other"), panel_args(direction="Up"),
                                  panel_args(bg="First"), panel_args(weight="0.5"), panel_args(enable="yes"),
                                  panel_args(sep=None)])
def test_parse_panel_args_bad(args):
    r = couple.parse_panel_args(args)
    assert r.panel is None and r.warn and r.reason


class _Script:
    def __init__(self, start, end, title="Forge Couple"):
        self.args_from, self.args_to, self._title = start, end, title

    def title(self):
        return self._title


class _Runner:
    def __init__(self, scripts):
        self.alwayson_scripts = scripts


class _P:
    def __init__(self, scripts, args):
        self.scripts = _Runner(scripts)
        self.script_args = args


OTHER_BEFORE = ("a", 1, {"x": 1})
OTHER_AFTER = (["keep"], None)


def full_args(**kw):
    return OTHER_BEFORE + tuple(panel_args(**kw)) + OTHER_AFTER


SPAN = (3, 3 + couple.ARG_COUNT)


def test_read_panel():
    p = _P([_Script(0, 3, "Other"), _Script(*SPAN)], full_args(enable=True, mode="Mask"))
    r = couple.read_panel(p)
    assert r.span == SPAN and r.panel["enable"] and r.panel["mode"] == "Mask"
    assert couple.read_panel(_P([], full_args())) == couple.PANEL_NOT_INSTALLED
    bad = couple.read_panel(_P([_Script(3, 99)], full_args()))
    assert bad.panel is None and bad.warn


def test_replace_args_on():
    args = full_args(enable=False, mode="Advanced", sep="COUPLE", use_tile=False, parser="< >")
    new = couple.replace_args(args, SPAN, enable=True, direction="vertical", background="first",
                              background_weight=0.3)
    assert isinstance(new, tuple) and new is not args and len(new) == len(args)
    assert new[:3] == OTHER_BEFORE and new[-2:] == OTHER_AFTER
    assert all(a is b for a, b in zip(new[:3] + new[-2:], args[:3] + args[-2:]))
    part = new[SPAN[0]:SPAN[1]]
    assert part[:7] == (True, True, "Basic", "COUPLE", "Vertical", "First Line", 0.3)
    assert part[7:] == args[SPAN[0] + 7:SPAN[1]]
    assert args[SPAN[0]] is False  # input untouched
    r = couple.parse_args(list(part))
    assert r.settings["direction"] == "vertical" and r.settings["background"] == "first"
    for bg, lab in ((None, "None"), ("last", "Last Line")):
        assert couple.replace_args(args, SPAN, enable=True, direction="horizontal", background=bg,
                                   background_weight=0.5)[SPAN[0] + 5] == lab


def test_replace_args_off_and_list():
    args = list(full_args(enable=True, mode="Mask", direction="Vertical"))
    new = couple.replace_args(args, SPAN, enable=False)
    assert isinstance(new, list) and new is not args
    assert new[SPAN[0]] is False and new[SPAN[0] + 1:] == args[SPAN[0] + 1:] and new[:3] == args[:3]


@pytest.mark.parametrize("kw", [
    dict(span=(0, 17), enable=True, direction="up", background=None, background_weight=0.5),
    dict(span=(0, 17), enable=True, direction="horizontal", background="First Line", background_weight=0.5),
    dict(span=(0, 16), enable=False),
    dict(span=(10, 27), enable=False),
    dict(span=(0, 17), enable=1),
])
def test_replace_args_bad(kw):
    span = kw.pop("span")
    with pytest.raises((ValueError, TypeError)):
        couple.replace_args(tuple(panel_args()) + (), span, **kw)


# ---- decision ---------------------------------------------------------------------------------------------

def panel(**kw):
    return couple.parse_panel_args(panel_args(**kw)).panel


BLOCKS = {
    "Duo": {"category": "PPose", "text": "2girls\n%PChar\n%PChar", "couple": ON_H},
    "DuoV": {"category": "PPose", "text": "2girls\n%PChar\n%PChar", "couple": ON_V},
    "DuoSame": {"category": "PPose", "text": "2girls\n%PChar", "couple": dict(ON_H)},
    "Solo": {"category": "PPose", "text": "standing", "couple": OFF},
    "Solo2": {"category": "PPose", "text": "sitting", "couple": OFF},
    "Plain": {"category": "PPose", "text": "lying"},
    "Broken": {"category": "PPose", "text": "x", "couple": "on"},
    "Alice": {"category": "PChar", "text": "alice"},
}


def uses(*names):
    return [{"block": n, "via": "block", "depth": 0} for n in names]


def test_no_setting_leaves():
    d = cs.decide(panel(), "~Plain", uses("Plain", "Alice", "Broken"), BLOCKS)
    assert d.action == "leave" and not d.notes and not d.warnings and d.settings is None
    d = cs.decide(panel(enable=True), "~Plain", uses("Plain"), BLOCKS)
    assert d.action == "leave" and d.settings["mode"] == "basic"  # the panel's own regions


def test_on_switches_on_with_block_settings():
    p = panel(enable=False, sep="COUPLE", parser="< >", disable_hr=False)
    d = cs.decide(p, "masterpiece, %PPose", uses("Duo", "Alice"), BLOCKS)
    assert (d.action, d.block, d.couple, d.changed) == ("on", "Duo", ON_H, True)
    assert d.args == {"enable": True, "direction": "horizontal", "background": None, "background_weight": 0.5}
    assert d.settings == {"separator": "COUPLE", "background": None, "direction": "horizontal", "mode": "basic",
                          "hires": True, "common_parser": "< >"}
    assert not d.warnings
    same = cs.decide(panel(enable=True), "%PPose", uses("Duo"), BLOCKS)
    assert same.action == "on" and same.changed is False


def test_leftmost_on_wins_and_conflict_warns():
    d = cs.decide(panel(), "x", uses("Alice", "DuoV", "Duo"), BLOCKS)
    assert d.block == "DuoV" and d.couple == ON_V
    assert len(d.warnings) == 1 and "~DuoV wins" in d.warnings[0] and "~Duo On" in d.warnings[0]
    # equal settings: no warning; repeated uses count once
    d = cs.decide(panel(), "x", uses("Duo", "Duo", "DuoSame"), BLOCKS)
    assert d.block == "Duo" and not d.warnings


def test_on_beats_off_and_off_alone():
    d = cs.decide(panel(enable=True), "x", uses("Solo", "Duo", "Solo2"), BLOCKS)
    assert d.action == "on" and d.block == "Duo"
    d = cs.decide(panel(enable=True, mode="Advanced"), "x", uses("Plain", "Solo", "Solo2"), BLOCKS)
    assert (d.action, d.block, d.args, d.settings, d.changed) == ("off", "Solo", {"enable": False}, None, True)
    d = cs.decide(panel(enable=False), "x", uses("Solo"), BLOCKS)
    assert d.action == "off" and d.changed is False


def test_sub_and_nested_uses_count():
    u = [{"block": "Alice", "via": "block", "depth": 0},
         {"block": "Duo", "via": "sub", "depth": 2, "sub": "x"}]
    assert cs.decide(panel(), "x", u, BLOCKS).block == "Duo"


def test_template_with_own_lines_is_left():
    for tmpl, sep in (("%PQ\n%PPose", ""), ("a COUPLE ~Duo", "COUPLE")):
        d = cs.decide(panel(sep=sep), tmpl, uses("Duo"), BLOCKS)
        assert d.action == "leave" and "own Couple lines (2 pieces)" in d.notes[0]
    # a newline is not a piece when the separator is something else
    assert cs.decide(panel(sep="COUPLE"), "%PQ\n%PPose", uses("Duo"), BLOCKS).action == "on"


def test_tile_mode_and_advanced_mask_are_left():
    for p in (panel(use_tile=True), panel(enable=True, use_tile=True)):
        d = cs.decide(p, "x", uses("Duo"), BLOCKS)
        assert d.action == "leave" and "Tile" in d.notes[0]
    for mode in ("Advanced", "Mask"):
        d = cs.decide(panel(enable=True, mode=mode), "x", uses("Duo"), BLOCKS)
        assert d.action == "leave" and mode in d.notes[0] and d.settings is None
        # a DISABLED panel left on Advanced / Mask is switched on in Basic (D2)
        d = cs.decide(panel(enable=False, mode=mode), "x", uses("Duo"), BLOCKS)
        assert d.action == "on" and d.settings["mode"] == "basic"


def test_integration_off_and_no_couple():
    d = cs.decide(panel(enable=True), "x", uses("Duo"), BLOCKS, integration=False)
    assert d.action == "leave" and d.settings is None and d.notes == [cs.NOTE_INTEGRATION_OFF]
    assert cs.decide(panel(), "x", uses("Plain"), BLOCKS, integration=False).notes == []
    d = cs.decide(None, "x", uses("Duo"), BLOCKS)
    assert d.action == "leave" and d.notes == [cs.NOTE_NO_COUPLE]


def test_check_lines_with_real_expansion():
    p = panel()
    d = cs.decide(p, "%PPose", uses("Duo"), BLOCKS)
    blocks = {"Duo": BLOCKS["Duo"], "Alice": BLOCKS["Alice"]}
    r = expansion.expand_positive("~Duo", blocks, 1, couple=d.settings)
    assert r.structure["kind"] == "regions"
    assert cs.check_lines(d, r.structure) is d
    two = {"Pair": {"category": "PPose", "text": "2girls\nalice", "couple": ON_V}}  # 2 lines, needs 3
    d2 = cs.decide(p, "~Pair", uses("Pair"), two)
    r2 = expansion.expand_positive("~Pair", two, 1, couple=d2.settings)
    assert r2.structure["kind"] == "single"
    c = cs.check_lines(d2, r2.structure)
    assert c.action == "leave" and c.args is None and c.block == "Pair"
    assert "has 1 line(s) (needs 3)" in c.warnings[-1]
    off = cs.decide(p, "x", uses("Solo"), BLOCKS)
    assert cs.check_lines(off, None) is off
    assert cs.check_lines(d, None).action == "leave"


def test_job_decision():
    on = cs.decide(panel(), "x", uses("Duo"), BLOCKS)
    on_again = cs.decide(panel(), "y", uses("Alice", "Duo"), BLOCKS)
    onv = cs.decide(panel(), "x", uses("DuoV"), BLOCKS)
    off = cs.decide(panel(), "x", uses("Solo"), BLOCKS)
    leave = cs.decide(panel(), "x", uses("Plain"), BLOCKS)
    first, warn = cs.job_decision([on, on_again])
    assert first is on and warn is None
    first, warn = cs.job_decision([on, onv, on_again, off, leave])
    assert first is on and warn == cs.WARN_IMAGES.format(images="2, 4, 5")
    assert cs.job_decision([leave, cs.decide(panel(), "z", uses("Alice"), BLOCKS)]) == (leave, None)
    assert cs.job_decision([])[1] is None and cs.job_decision([]).__getitem__(0).action == "leave"


def test_template_pieces_matches_expand_lines():
    # E2 uses the same template count as expand_lines' "pieces": with enough pieces every piece is a line.
    blocks = {"A": {"category": "C", "text": "a"}}
    for tmpl in ("x", "x\ny", "x\ny\nz", "~A\n%C\nq", "a COUPLE b"):
        n = engine.template_pieces(tmpl, NL)
        assert n == tmpl.count("\n") + 1
        if n >= 2:
            _, st = engine.expand_lines(tmpl, blocks, 0, separator=NL, background=None)
            assert len(st["lines"]) == n
    assert engine.template_pieces("a COUPLE b COUPLE c", "COUPLE") == 3
    assert engine.template_pieces("", NL) == 1
    with pytest.raises(ValueError):
        engine.template_pieces("x", "")


# ---- E2 pick stability -----------------------------------------------------------------------------------

POSE_BLOCKS = {
    "Stand": {"category": "PPose", "text": "standing"},
    "Sit": {"category": "PPose", "text": "sitting, %PChar", "weight": 2},
    "Hug": {"category": "PPose", "text": "2girls, hugging\n%PChar, %PEmo\n%PChar, %PEmo", "couple": ON_H},
    "Duo": {"category": "PPose", "text": "duo\n%PChar", "couple": ON_V},
    "Trio": {"category": "PPose", "text": "group\n%PChar\n%PChar\n%PChar", "weight": 3},
    "Alice": {"category": "PChar", "text": "alice", "lora": "<lora:alice:1>"},
    "Bella": {"category": "PChar", "text": "bella"},
    "Cara": {"category": "PChar", "text": "cara"},
    "happy": {"category": "PEmo", "text": "smile"},
    "sad": {"category": "PEmo", "text": "frown"},
    "Q": {"category": "PQ", "text": "masterpiece"},
}


@pytest.mark.parametrize("template", ["%PPose", "masterpiece, %PPose", "%PQ, %PPose"])
@pytest.mark.parametrize("background", [None, "first", "last"])
def test_single_piece_template_picks_do_not_shift(template, background):
    shown, regions = set(), 0
    for seed in range(300):
        off = expansion.expand_positive(template, POSE_BLOCKS, seed)
        on = expansion.expand_positive(template, POSE_BLOCKS, seed, couple={"separator": NL,
                                                                             "background": background})
        # the "regions" path tags each pick with its line ("region"); the picks themselves must be equal
        assert [{k: v for k, v in p.items() if k != "region"} for p in on.picks] == off.picks, seed
        shown.update(p["block"] for p in off.picks if p.get("kind") == "category")
        regions += on.structure["kind"] == "regions"
    assert {"Hug", "Duo", "Trio", "Stand", "Sit"} <= shown  # every pose (multi-line ones too) was drawn
    assert 50 < regions < 300  # both paths ("regions" and "single") were really compared
