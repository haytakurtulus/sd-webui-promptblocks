"""Prompt syntax: symbols, NAME_PATTERN, the token regex and token helpers (rename, references, unknown /
all-inactive warnings), plus the separator clean-up the engine uses for silenced tokens. Pure Python, no
WebUI imports. Expansion itself lives in pb_core/engine.py (randomness engine v2, design notes 54) and is
called through pb_core/expansion.py; this module no longer expands anything."""
import re

from .lora import block_lora
from .subs import normalize_subs
from .weights import in_category, is_active

BLOCK_SYMBOL = "~"
CATEGORY_SYMBOL = "%"
SUB_SEPARATOR = "."
SLOT_DRAW_SEPARATOR = "*"
CHANCE_SEPARATOR = "?"
MAX_DEPTH = 5
NAME_PATTERN = r"[A-Za-z][A-Za-z0-9_]*"
SUB_JOINER = ", "
# What a silenced token returns in the engine until _clean() removes it together with one neighbouring ","
# separator (design notes 38). Never left in the output of an expansion.
_SILENT = "\x00"

# ~name, ~name.sub, ~name*slot, %Category or %Category?NN. The ".sub" / "*slot" part only belongs to the token when a
# valid name follows the separator (so "~saber." / "~saber*" is block saber + a literal "." / "*").
# A token has at most one of the two parts: "~a.b*c" is ~a.b + literal "*c", "~a*b.c" is ~a*b + ".c".
# %Category never takes a ".sub" or "*slot" part. Its "?NN" part (design notes 43, 54.3 / O8) is a canonical
# whole number 0..100 ("0", "1".."99" without a leading zero, "100") not followed by a letter, digit, "_" or
# ".digit"; "?0" is valid (always lost at Generate). A "?" followed by a digit that does not form such a
# number is a MALFORMED chance token ("?05", "?00", "?150", "?30.5", "?100.0", "?30x", "?3_"): the token is
# the category part plus the whole run after "?" (word characters and ".digit" pieces). The engine leaves a
# malformed token untouched (never expanded, no pick / roll / slot / ban / LoRA) and the preview warns about
# it (find_malformed). A "?" not followed by a digit ("%C?", "%C? x", "%C?.5") is plain %C + literal text.
# Groups: 1 = "~", 2 = block name, 3 = sub name (or None), 4 = slot name (or None),
#         5 = "%", 6 = category name, 7 = chance digits (or None), 8 = malformed run after "?" (or None).
_TOKEN = re.compile(
    "(" + re.escape(BLOCK_SYMBOL) + ")(" + NAME_PATTERN + ")"
    "(?:" + re.escape(SUB_SEPARATOR) + "(" + NAME_PATTERN + ")"
    "|" + re.escape(SLOT_DRAW_SEPARATOR) + "(" + NAME_PATTERN + "))?"
    "|(" + re.escape(CATEGORY_SYMBOL) + ")(" + NAME_PATTERN + ")"
    "(?:" + re.escape(CHANCE_SEPARATOR) + r"(?:(100|[1-9][0-9]?|0)(?!\w|\.\d)|(\d(?:\w|\.\d)*)))?"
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
    # NN (int 0..100; 0 is a real value) of a valid %Category?NN match (section 43), else None.
    return int(m.group(7)) if m.group(7) is not None else None


def _malformed(m):
    # True for a malformed chance token such as %Category?05 (design notes 54.3 / O8).
    return m.group(8) is not None


def has_chance_token(text):
    """True if `text` itself (no block texts) contains a valid %Category?NN token (section 43), incl. ?0.
    A malformed one (?05, ?150, ...) is never expanded and does not count."""
    return CHANCE_SEPARATOR in text and any(m.group(7) is not None for m in _TOKEN.finditer(text))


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


def _append_lora(text, lora):
    # Section 9 (block LoRA, used by the engine): literal append with the joiner; an empty insertion gives just the LoRA (no leading ", ").
    if lora is None:
        return text
    return text + SUB_JOINER + lora if text.strip() else lora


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


def replace_tokens(text, fn, with_chance=False):
    """Call fn(symbol, name, sub, slot) for every token of `text` (only the given string, no block
    texts), tokenised exactly like the engine: `sub` is set for ~name.sub, `slot` for ~name*slot (both
    None otherwise and for %Category). A str return value replaces the token (incl. a "?NN" part), None keeps
    it. `with_chance`: fn gets a fifth argument, NN of %Category?NN (0..100) or None (section 43).
    A malformed chance token (%Category?05, design notes 54.3) is not a token here: fn is not called for it
    and it is kept as is (the engine never expands it)."""
    def repl(m):
        if _malformed(m):
            return m.group(0)
        symbol, name, sub = _parts(m)
        extra = (_chance_part(m),) if with_chance else ()
        new = fn(symbol, name, sub, _slot_part(m), *extra)
        return m.group(0) if new is None else new

    return _TOKEN.sub(repl, text)


def token_names(text):
    """(symbol, name) of every token of `text` (only the given string), in text order; the block name for
    ~name, ~name.sub and ~name*slot, the category for %Category."""
    # Malformed chance tokens (never expanded, design notes 54.3) are left out.
    return [_parts(m)[:2] for m in _TOKEN.finditer(text) if not _malformed(m)]


def references(text, symbol, name):
    # True if text contains the exact token symbol+name (not just a prefix of a longer name).
    # ~name.sub and ~name*slot count as a reference to block name. A malformed chance token
    # (%name?05) counts as a reference to category name too, because rename_token renames it.
    return any(_parts(m)[:2] == (symbol, name) for m in _TOKEN.finditer(text))


def sub_references(text, parent, sub):
    # True if text contains the exact token ~parent.sub (a ~parent*slot draw is not one).
    return any(_parts(m) == (BLOCK_SYMBOL, parent, sub) for m in _TOKEN.finditer(text))


def rename_token(text, symbol, old, new):
    # symbol+old -> symbol+new; for blocks also ~old.sub -> ~new.sub and ~old*slot -> ~new*slot;
    # %old?NN -> %new?NN; a malformed chance suffix is kept as well (%old?05 -> %new?05).
    def repl(m):
        sym, name, sub = _parts(m)
        if sym == symbol and name == old:
            draw = _slot_part(m)
            if draw is not None:
                return symbol + new + SLOT_DRAW_SEPARATOR + draw
            if m.group(7) is not None:
                return symbol + new + CHANCE_SEPARATOR + m.group(7)
            if _malformed(m):
                return symbol + new + CHANCE_SEPARATOR + m.group(8)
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
    # The engine leaves unknown names untouched, so any token still present
    # in the expanded text is a name that was not found at any depth. A "?NN" part (section 43) is not
    # part of the reported name. Malformed chance tokens are always left untouched and are reported by
    # find_malformed() instead, never here.
    seen = []
    for m in _TOKEN.finditer(expanded):
        if _malformed(m):
            continue
        token = CATEGORY_SYMBOL + m.group(6) if m.group(7) is not None else m.group(0)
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
        if symbol != CATEGORY_SYMBOL or cat in result or _malformed(m):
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


def find_malformed(expanded):
    """Distinct malformed chance tokens (%Category?05, ?150, ?30.5, ...; design notes 54.3 / O8) of the
    expanded text, in text order. The engine leaves them untouched at every depth, so nested ones are
    found too."""
    seen = []
    for m in _TOKEN.finditer(expanded):
        if _malformed(m) and m.group(0) not in seen:
            seen.append(m.group(0))
    return seen


def preview_malformed(expanded, blocks):
    """find_malformed() of the expanded text without the block LoRA texts (as preview_warnings)."""
    return find_malformed(_without_loras(expanded, blocks))
