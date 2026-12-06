"""Small shared text helpers for UI / status strings (pure, no imports, so every pb_core module and the ui
package can use it without import cycles)."""


def plural_s(n):
    """The plural suffix only: "" for exactly 1, else "s" (for words built around the number)."""
    return "" if n == 1 else "s"


def plural(n, word):
    """"1 block" / "0 blocks" / "2 blocks": the number, a space and `word` with an "s" unless n == 1."""
    return f"{n} {word}{plural_s(n)}"
