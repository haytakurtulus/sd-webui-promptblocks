"""Design notes 54.7 / 54.10 item 2 / 57: "⚠ Creates N Forge Couple region lines" - engine.couple_lines (the
engine's own break rule), the route body couple_hint.hint_response, the health check's couple_lines finding,
couple.installed."""
import pathlib
import re

import pytest

from pb_core import couple, couple_hint, engine, health

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ---- engine.couple_lines ----

@pytest.mark.parametrize("text, separator, n", [
    # Couple's default separator (new line): every block new line breaks; a word is plain text.
    ("a\nb\nc", "\n", 3),
    ("a, b", "\n", 1),
    ("a\n\nb", "\n", 3),
    ("a\n", "\n", 2),
    ("a COUPLE b", "\n", 1),
    # Word separator (design notes 57): only the separator breaks; block new lines are plain text.
    ("a SEP b", "SEP", 2),
    ("a\nb", "SEP", 1),
    ("a SEP b\nc", "SEP", 2),
    ("a SEPS b", "SEP", 2),  # matched like Couple's own str.split
    ("aSEPb", "SEP", 2),
    ("a --- b\nc --- d", "---", 3),
    ("a\nb", "---", 1),
    ("a---b---c", "---", 3),
    # A break inside a ~ / % token is not a break; tokens are not expanded.
    ("~COUPLE, x", "COUPLE", 1),
    ("%PCharacter, ~saber", "\n", 1),
    ("", "\n", 1),
])
def test_couple_lines(text, separator, n):
    assert engine.couple_lines(text, separator) == n


def test_couple_lines_not_text_is_one():
    assert engine.couple_lines(None, "\n") == 1
    assert engine.couple_lines(5, "\n") == 1


@pytest.mark.parametrize("separator", ["", None, 5])
def test_couple_lines_bad_arguments(separator):
    with pytest.raises(ValueError):
        engine.couple_lines("a", separator)


def test_couple_lines_has_no_marker_argument():
    with pytest.raises(TypeError):
        engine.couple_lines("a\nb", "\n", "COUPLE")


CROSS_TEXTS = [
    "a\nb\nc", "a, b", "a\nb", "a COUPLE b", "a COUPLE b COUPLE c", "a SEP b", "a SEP b\nc", "x COUPLE\ny",
    "a\n\nb", "1girl\n%PCharacter, smile\n%PCharacter", "~COUPLE x", "a COUPLES b SEPS c", "a --- b\nc",
]
CROSS_SEPARATORS = ["\n", "SEP", "COUPLE", "---"]


@pytest.mark.parametrize("separator", CROSS_SEPARATORS)
@pytest.mark.parametrize("text", CROSS_TEXTS)
def test_couple_lines_agrees_with_expand_lines(text, separator):
    # One block holding the text, used alone in the template: with no background line Couple needs 2 lines,
    # so expand_lines gives "regions" with exactly the block's own line count, or "single" for 1 line.
    blocks = {"X": {"category": "C", "text": text},
              "PCharacter1": {"category": "PCharacter", "text": "alice"},
              "COUPLE": {"category": "Odd", "text": "cx"}}
    n = engine.couple_lines(text, separator)
    out, structure = engine.expand_lines("~X", blocks, 0, separator=separator, background=None)
    if n >= 2:
        assert structure["kind"] == "regions"
        assert len(structure["lines"]) == n == len(out.split(separator))
    else:
        assert structure["kind"] == "single"
        assert len(out.split(separator)) == 1


@pytest.mark.parametrize("separator", CROSS_SEPARATORS)
def test_couple_lines_agrees_for_sub_block_texts(separator):
    for text in CROSS_TEXTS:
        blocks = {"X": {"category": "C", "text": "base",
                        "subs": [{"name": "part", "text": text, "mode": "include"}]},
                  "COUPLE": {"category": "Odd", "text": "cx"}}
        n = engine.couple_lines(text, separator)
        _, structure = engine.expand_lines("~X.part", blocks, 0, separator=separator, background=None)
        assert (len(structure["lines"]) if structure["kind"] == "regions" else 1) == n, text


# ---- couple_hint.hint_response (body of POST /promptblocks/couple_lines) ----

def test_hint_lines_wording():
    assert couple_hint.text_line(3) == "⚠ Creates 3 Forge Couple region lines"
    assert couple_hint.text_line(1) == ""
    assert couple_hint.sub_line("outfit", 2) == "⚠ Sub-block outfit creates 2 Forge Couple region lines"
    assert couple_hint.sub_line("outfit", 1) == ""


def test_hint_default_separator():
    out = couple_hint.hint_response("", "2girls\n%PCharacter\n%PCharacter",
                                    [{"name": "outfit", "text": "a\nb"}, {"name": "flat", "text": "x"},
                                     {"name": "", "text": ""}])
    assert out == {"text": "⚠ Creates 3 Forge Couple region lines",
                   "subs": ["⚠ Sub-block outfit creates 2 Forge Couple region lines"]}


def test_hint_separator_is_converted_like_couple():
    # "\\n" typed in Couple's box is a new line; "\\t" a space (blank -> new line).
    assert couple_hint.hint_response("\\n", "a\nb", [])["text"] == "⚠ Creates 2 Forge Couple region lines"
    assert couple_hint.hint_response("\\t", "a\nb", [])["text"] == "⚠ Creates 2 Forge Couple region lines"


def test_hint_word_separator_new_lines_are_plain_text():
    # Design notes 57: with a word separator, block new lines are plain text; only the separator breaks.
    out = couple_hint.hint_response("COUPLE", "a\nb", [{"name": "s", "text": "x COUPLE y"}])
    assert out == {"text": "", "subs": ["⚠ Sub-block s creates 2 Forge Couple region lines"]}
    assert couple_hint.hint_response("---", "a\nb --- c", [])["text"] == "⚠ Creates 2 Forge Couple region lines"
    # The default separator (blank -> new line): the new line breaks, the word is plain text.
    out = couple_hint.hint_response("", "a\nb", [{"name": "s", "text": "x COUPLE y"}])
    assert out == {"text": "⚠ Creates 2 Forge Couple region lines", "subs": []}


def test_hint_word_separator():
    assert couple_hint.hint_response("SEP", "a SEP b SEP c", [])["text"] == "⚠ Creates 3 Forge Couple region lines"
    assert couple_hint.hint_response("SEP", "a\nb", [])["text"] == ""
    assert couple_hint.hint_response("SEP", "a SEP b\nc", [])["text"] == "⚠ Creates 2 Forge Couple region lines"


def test_hint_has_no_marker_argument():
    with pytest.raises(TypeError):
        couple_hint.hint_response("", "a\nb", [], marker="COUPLE")


def test_hint_no_separator_no_warning():
    # The JS sends no separator when Couple's widget is not on the page.
    assert couple_hint.hint_response(None, "a\nb\nc", [{"name": "s", "text": "a\nb"}]) == {"text": "", "subs": []}


def test_hint_integration_off_no_warning():
    # Owner 2026-12-15: "Forge Couple integration" off -> no warning at all.
    rows = [{"name": "s", "text": "a\nb"}]
    assert couple_hint.hint_response("", "a\nb\nc", rows, enabled=False) == {"text": "", "subs": []}
    assert couple_hint.hint_response("", "a\nb\nc", rows, enabled=None) == {"text": "", "subs": []}
    assert couple_hint.hint_response("", "a\nb\nc", rows, enabled=True)["text"] != ""


def test_hint_unnamed_row_and_bad_rows():
    out = couple_hint.hint_response("", None, [None, "x", {"name": None, "text": "a\nb"}, {"text": 5}])
    assert out == {"text": "", "subs": ["⚠ Sub-block #3 creates 2 Forge Couple region lines"]}
    assert couple_hint.hint_response("", "a", "not a list") == {"text": "", "subs": []}


def test_hint_limits():
    long = "a\n" * (couple_hint.MAX_TEXT_CHARS // 2 + 1)
    assert couple_hint.hint_response("", long, [])["text"] == ""
    rows = [{"name": f"s{i}", "text": "a\nb"} for i in range(couple_hint.MAX_SUB_ROWS + 5)]
    assert len(couple_hint.hint_response("", "", rows)["subs"]) == couple_hint.MAX_SUB_ROWS


# ---- health: couple_lines finding ----

BLOCKS = {
    "pose": {"category": "PPose", "text": "2girls\n%PCharacter\n%PCharacter"},
    "worded": {"category": "PPose", "text": "2girls COUPLE %PCharacter COUPLE %PCharacter"},
    "outfit": {"category": "Clothes", "text": "plain",
               "subs": [{"name": "layers", "text": "jacket\nskirt", "mode": "include"}]},
    "flat": {"category": "PCharacter", "text": "1girl, smile"},
}


def couple_findings(findings):
    return [(f["block"], f["sub"]) for f in findings if f["kind"] == "couple_lines"]


def test_health_couple_flag_off_no_findings():
    assert couple_findings(health.report(BLOCKS)) == []


def test_health_couple_default_separator():
    # Couple's default separator (new line): block new lines break; the word COUPLE in "worded" is plain text.
    findings = health.report(BLOCKS, couple=True)
    assert couple_findings(findings) == [("outfit", "layers"), ("pose", None)]
    pose = next(f for f in findings if f["kind"] == "couple_lines" and f["block"] == "pose")
    assert pose["detail"] == ("creates 3 Forge Couple region lines with Couple's default separator (new line); "
                              "every new line in a block text starts a region line (with another Couple "
                              "separator, e.g. `COUPLE`, new lines in block texts are plain text)")
    assert "marker" not in pose["detail"].lower()


def test_health_report_has_no_marker_argument():
    with pytest.raises(TypeError):
        health.report(BLOCKS, couple=True, marker="COUPLE")


def test_health_couple_report_format():
    findings = health.report(BLOCKS, couple=True)
    text = health.format_report(findings, len(BLOCKS))
    assert "**Note: blocks that create Forge Couple region lines" in text
    assert "(often intended, e.g. pose blocks)** (2)" in text
    assert "- `outfit.layers`: creates 2 Forge Couple region lines" in text
    assert text.startswith("**Health check: no problems, 2 notes** (checked 4 blocks)")


def test_health_couple_lines_are_notes_not_problems():
    notes = health.report(BLOCKS, couple=True)
    assert all(health.is_note(f) for f in notes) and len(notes) == 2
    assert health.summary_line(notes) == "Health check: no problems, 2 notes"
    assert health.summary_line(notes[:1]) == "Health check: no problems, 1 note"
    blocks = dict(BLOCKS, bad={"category": "C", "text": "~nowhere"})
    findings = health.report(blocks, couple=True)
    assert health.summary_line(findings) == "Health check: 1 problem in 1 block, 2 notes"
    assert health.summary_line(health.report(blocks)) == "Health check: 1 problem in 1 block"
    assert "couple_lines" in health.NOTE_KINDS


def test_health_couple_broken_blocks_never_raise():
    broken = {"a": "not a dict", "b": {"text": 5}, "c": {"category": "C", "text": "x\ny", "subs": "bad"}}
    assert couple_findings(health.report(broken, couple=True)) == [("c", None)]


# ---- couple.installed ----

class _Script:
    def __init__(self, title, filename="x.py"):
        self._title, self.filename = title, filename

    def title(self):
        return self._title


class _Runner:
    def __init__(self, *scripts):
        self.alwayson_scripts = list(scripts)


def test_couple_installed():
    assert couple.installed([None, _Runner(_Script("Other")), _Runner(_Script("Forge Couple"))])
    assert couple.installed([_Runner(_Script("renamed", "C:/x/scripts/forge_couple.py"))])
    assert not couple.installed([None, _Runner(_Script("Other"))])
    assert not couple.installed(None)
    assert not couple.installed([object()])


# ---- the JS sends what the route reads ----

def test_js_reads_couple_separator_and_posts_route():
    js = (ROOT / "javascript" / "promptblocks_30_tab.js").read_text(encoding="utf-8")
    assert "/promptblocks/couple_lines" in js
    assert "#forge_couple_t2i" in js and ".fc_separator input" in js
    route = (ROOT / "scripts" / "promptblocks.py").read_text(encoding="utf-8")
    assert '@app.post("/promptblocks/couple_lines")' in route
    # Owner 2026-12-15: the route and the health check follow the "Forge Couple integration" setting.
    assert "enabled=option(COUPLE_OPTION, False)" in route
    assert "if not option(COUPLE_OPTION, False):" in route
    # Design notes 57: the "Region marker in blocks" setting is gone.
    assert "promptblocks_region_marker" not in route and "region_marker" not in route
    for field in ("separator", "text", "subs"):
        assert re.search(r"\b%s\b" % field, js)
