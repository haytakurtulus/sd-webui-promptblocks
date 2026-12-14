"""Ban event texts for the engine v2 keys (design notes 54.8, rendered in step 3b): "ancestor", "cycle" and
"lines" in bans.ban_lines (preview) and bans.console_line (ASCII console)."""
import pytest

from pb_core import bans, engine

ANC_KEPT = {"kind": "kept_out", "by": ["x"], "block": "x", "category": "PChar", "ancestor": "P"}
ANC_CALL = {"kind": "silenced", "by": ["x"], "token": "~x", "ancestor": "P"}
CYCLE = {"kind": "silenced", "by": ["a"], "token": "~b", "cycle": True}
CYCLE_VIA = {"kind": "silenced", "by": ["a"], "token": "~b", "via": "%PChar", "cycle": True}
CYCLE_EMPTY = {"kind": "silenced", "by": [], "token": "~b", "cycle": True}
LINES_KEPT = {"kind": "kept_out", "by": ["x"], "block": "x", "category": "PPose", "lines": True}
LINES_CALL = {"kind": "silenced", "by": ["x"], "token": "~x", "lines": True}


@pytest.mark.parametrize("event,want", [
    (ANC_KEPT, "~x skipped in %PChar: it bans its own parent ~P"),
    (ANC_CALL, "~x silenced: it bans its own parent ~P"),
    (CYCLE, "~a and ~b ban each other: ~b silenced (first in prompt wins)"),
    (CYCLE_VIA, "~a and ~b ban each other: ~b (picked by %PChar) silenced (first in prompt wins)"),
    (CYCLE_EMPTY, "~b silenced (ban cycle)"),
    (LINES_KEPT, "~x skipped in %PPose: it would add Couple lines"),
    (LINES_CALL, "~x silenced: it would add Couple lines"),
])
def test_each_new_key_has_its_line(event, want):
    assert bans.ban_lines([event]) == ["⛔ " + want]
    assert bans.console_line([event]) == want and want.isascii()


@pytest.mark.parametrize("event", [
    {"kind": "silenced", "by": [], "token": "~x"},
    {"kind": "silenced", "by": [], "token": "%P", "empty": True},
    {"kind": "kept_out", "by": [], "block": "x", "category": "P"},
    {"kind": "redrawn", "by": [], "block": "x", "category": "P", "new": "y"},
    CYCLE_EMPTY,
])
def test_empty_by_never_gives_a_leading_colon(event):
    line = bans.console_line([event])
    assert line and not line.startswith(":") and not line.startswith(" ")
    assert not bans.ban_lines([event])[0].startswith("⛔ :")


def test_old_texts_unchanged():
    assert bans.console_line([{"kind": "silenced", "by": ["ninja"], "token": "~happy"}]) == "ninja: ~happy silenced"
    assert bans.console_line([{"kind": "silenced", "by": ["x2"], "token": "~z1", "via": "%Z"}]) == \
        "x2: ~z1 (picked by %Z) silenced"
    assert bans.console_line([{"kind": "kept_out", "by": ["n"], "block": "k", "category": "P"}]) == \
        "n: ~k kept out of %P"


def test_real_engine_events_render():
    # Ancestor: P's text calls ~x, and x bans P -> silenced with the ancestor text.
    blocks = {"P": {"category": "A", "text": "p, ~x"}, "x": {"category": "B", "text": "x", "bans": ["~P"]}}
    ev = []
    engine.expand("~P", blocks, 0, ban_events=ev)
    assert any(e.get("ancestor") == "P" for e in ev)
    assert "~x silenced: it bans its own parent ~P" in bans.console_line(ev)
    # Cycle: a and b ban each other -> the left one wins.
    blocks = {"a": {"category": "A", "text": "a", "bans": ["~b"]}, "b": {"category": "B", "text": "b", "bans": ["~a"]}}
    ev = []
    assert engine.expand("~a, ~b", blocks, 0, ban_events=ev) == "a"
    line = bans.console_line(ev)
    assert ": " not in line[:2] and "silenced" in line
    for e in ev:
        assert not bans.console_line([e]).startswith(":")
