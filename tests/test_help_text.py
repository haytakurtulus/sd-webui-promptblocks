"""The tab's "How it works" text (pb_core/ui/help_text.py) names the real labels of the controls it explains.
Checked in the source text: importing pb_core.ui would import gradio, which system Python does not have."""

import os

from pb_core import lora_draft, lora_inbox

EXT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def help_source():
    with open(os.path.join(EXT, "pb_core", "ui", "help_text.py"), encoding="utf-8") as f:
        return f.read()


def test_new_sections_are_present():
    text = help_source()
    for heading in ("**ADetailer**", "**Keep main LoRAs in ADetailer**", "**Create from LoRA**",
                    "**LoRA drafts**", "**Civitai buttons**"):
        assert heading in text


def test_inbox_labels_match_the_buttons():
    text = help_source()
    for label in (lora_inbox.ADD_ALL_LABEL, lora_inbox.ONLY_NEW_LABEL, lora_inbox.ASK_AGAIN_LABEL,
                  lora_draft.USED.strip()):
        assert label in text
    for label in ("Put into form", "Open next", "Dismiss all shown", "Show dismissed", "Restore",
                  "Waiting for info", "lora_drafts.json"):
        assert label in text
    assert lora_inbox.gallery_label("noinfo", 0).split(" (")[0] in text


def test_layout_still_uses_these_button_labels():
    with open(os.path.join(EXT, "pb_core", "ui", "layout.py"), encoding="utf-8") as f:
        layout = f.read()
    for label in ("Put into form", "Open next", "Dismiss", "Dismiss all shown", "Show dismissed", "Restore",
                  "Create from LoRA"):
        assert '"%s"' % label in layout
    with open(os.path.join(EXT, "scripts", "promptblocks.py"), encoding="utf-8") as f:
        script = f.read()
    for label in ("Keep main LoRAs in ADetailer", "Add ADetailer text"):
        assert '"%s"' % label in script
