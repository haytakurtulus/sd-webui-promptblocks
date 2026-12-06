from pb_core import text


def test_plural_word():
    assert text.plural(0, "block") == "0 blocks"
    assert text.plural(1, "block") == "1 block"
    assert text.plural(2, "sub-block") == "2 sub-blocks"
    assert text.plural(1, "example block") == "1 example block"


def test_plural_suffix_only():
    assert text.plural_s(1) == ""
    assert text.plural_s(0) == "s"
    assert text.plural_s(5) == "s"
