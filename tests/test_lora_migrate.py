"""LoRA not in negative prompts + split_lora_tags (design notes section 13; the migration helper was removed in
section 50, split_lora_tags stays for the health check)."""
import pytest

from pb_core import engine
from pb_core.lora import split_lora_tags

LORA = "<lora:saber_v2:0.8>"


def make_blocks(with_lora=True):
    saber = {"category": "PCharacter", "text": "1girl, saber (fate)",
             "subs": [{"name": "armor", "text": "silver armor", "mode": "include"},
                      {"name": "dress", "text": "blue dress", "mode": "random"},
                      {"name": "a", "text": "outfit a", "mode": "include", "slot": "outfit"},
                      {"name": "b", "text": "outfit b", "mode": "random", "slot": "outfit"}]}
    rin = {"category": "PCharacter", "text": "rin tohsaka"}
    if with_lora:
        saber["lora"] = LORA
        rin["lora"] = "<lora:rin:1>"
    return {
        "saber": saber,
        "rin": rin,
        "scene": {"category": "PPose", "text": "running, ~saber, %PCharacter"},
    }


PROMPTS = ["~saber", "%PCharacter, %PCharacter", "~scene", "~saber.armor, ~saber", "~saber*outfit",
           "~rin, ~scene, %PCharacter"]


# ---- expand(lora=False) ----

@pytest.mark.parametrize("prompt", PROMPTS)
def test_negative_call_inserts_no_lora_and_same_picks(prompt):
    for seed in range(30):
        out_off = engine.expand(prompt, make_blocks(), seed, lora=False)
        out_plain = engine.expand(prompt, make_blocks(with_lora=False), seed)
        assert out_off == out_plain
        assert "<lora:" not in out_off


def test_default_and_lora_true_still_insert():
    blocks = make_blocks()
    a = engine.expand("~saber", blocks, 1)
    b = engine.expand("~saber", blocks, 1, lora=True)
    assert a == b and a.count(LORA) == 1


def test_lora_false_with_trace_same_as_lora_on():
    # LoRA is no random decision, so on/off gives the same sub-block trace.
    blocks = make_blocks()
    for seed in range(20):
        t1, t2 = [], []
        engine.expand("~scene, ~saber*outfit", blocks, seed, trace=t1, lora=False)
        engine.expand("~scene, ~saber*outfit", blocks, seed, trace=t2)
        assert t1 == t2


def test_lora_is_keyword_only():
    with pytest.raises(TypeError):
        engine.expand("~saber", make_blocks(), 0, None, None, False)


# ---- split_lora_tags ----

@pytest.mark.parametrize("text, clean, tags", [
    # none
    ("1girl, saber", "1girl, saber", []),
    ("", "", []),
    ("a,  b ,c", "a,  b ,c", []),  # no tag: user's formatting untouched
    # one
    ("1girl, saber, <lora:saber:0.8>", "1girl, saber", ["<lora:saber:0.8>"]),
    ("<lora:saber:0.8>, 1girl", "1girl", ["<lora:saber:0.8>"]),
    # several
    ("<lora:a:1>, x, <lyco:b:0.5>, y, <lora:c:1>", "x, y", ["<lora:a:1>", "<lyco:b:0.5>", "<lora:c:1>"]),
    ("x, <lora:a:1>, <lora:b:1>, y", "x, y", ["<lora:a:1>", "<lora:b:1>"]),
    # duplicates (first kept)
    ("<lora:a:1>, x, <lora:a:1>", "x", ["<lora:a:1>"]),
    ("<lora:a:1>, <lora:a:0.5>, x", "x", ["<lora:a:1>", "<lora:a:0.5>"]),
    # tag in the middle
    ("1girl, <lora:saber:0.8>, blonde hair", "1girl, blonde hair", ["<lora:saber:0.8>"]),
    ("1girl,<lora:saber:0.8>,blonde hair", "1girl,blonde hair", ["<lora:saber:0.8>"]),
    ("1girl <lora:saber:0.8> blonde", "1girl blonde", ["<lora:saber:0.8>"]),
    ("1girl, <lora:s:1> blonde", "1girl, blonde", ["<lora:s:1>"]),
    ("1girl <lora:s:1>, blonde", "1girl, blonde", ["<lora:s:1>"]),
    ("a, <lora:s:1>, , b", "a, b", ["<lora:s:1>"]),
    ("a<lora:s:1>b", "a b", ["<lora:s:1>"]),
    # only a tag
    ("<lora:saber:0.8>", "", ["<lora:saber:0.8>"]),
    ("  <lora:saber:0.8> , ", "", ["<lora:saber:0.8>"]),
    ("<lora:a:1>, <lyco:b:1>", "", ["<lora:a:1>", "<lyco:b:1>"]),
    # case-insensitive tag name, kept verbatim
    ("x, <LoRA:Saber:0.8>, <LYCO:b:1>", "x", ["<LoRA:Saber:0.8>", "<LYCO:b:1>"]),
    # newlines kept; a line that held only a tag disappears
    ("a, b,\n<lora:x:1>\nc", "a, b,\nc", ["<lora:x:1>"]),
    ("a, <lora:x:1>\nb, c", "a\nb, c", ["<lora:x:1>"]),
    ("a\n<lora:x:1>", "a", ["<lora:x:1>"]),
    ("<lora:x:1>\r\na", "a", ["<lora:x:1>"]),
    # spacing not next to a tag is not touched
    ("a,  b, <lora:x:1>", "a,  b", ["<lora:x:1>"]),
    # not a LoRA tag
    ("<hypernet:x:1>, <loraX:y>, lora:z", "<hypernet:x:1>, <loraX:y>, lora:z", []),
])
def test_split_lora_tags(text, clean, tags):
    assert split_lora_tags(text) == (clean, tags)


@pytest.mark.parametrize("text", ["a, , <lora:x:1>", ", <lora:x:1>, a", "a, <lora:x:1>, , <lora:y:1>, b",
                                  "<lora:x:1> , , a , <lora:y:1>"])
def test_split_leaves_no_comma_runs_or_edges(text):
    clean, _ = split_lora_tags(text)
    assert ", ," not in clean and ",," not in clean
    assert clean == clean.strip(" ,")


def test_split_non_string():
    assert split_lora_tags(None) == ("", [])
