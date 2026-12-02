"""Preview texts of the chance tokens %Category?NN (design notes section 43), from a
parser.expand(chance_events=...) list. Pure Python, no WebUI imports."""


def _line(e):
    state = e.get("state")
    if state == "lost":
        what = "not drawn"
    elif state == "dropped":
        what = f"skipped, slot {e['slot']} is taken"
    elif state == "banned":
        what = "silenced by a ban"
    else:
        what = e["block"] + (f" (takes slot {e['slot']})" if e.get("takes") else "")
    return f"🎲 {e['token']}: {what}"


def chance_lines(events):
    """One preview line per depth-0 chance token, text order, e.g.
    "🎲 %POutfit?30: Maid (takes slot Outfit)"."""
    return [_line(e) for e in events or []]


def occupied_slots(explicit, events):
    """Sorted slot names for the preview's occupied-slots line: `explicit` (parser.occupied_slots) plus
    the slots chance picks take."""
    return sorted(set(explicit) | {e["slot"] for e in events or [] if e.get("takes")})
