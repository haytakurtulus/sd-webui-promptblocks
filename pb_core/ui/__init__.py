"""PromptBlocks management tab (Gradio). Entry point: build_tab().

Where things are:
  layout.py     every component, in DOM order (Components: one key per component)
  groups.py     the input / output key lists of every listener (named once, reused)
  wiring.py     every .click / .input / .change / .then, with the shared concurrency group
  form.py       form load, block switch (tile / New), Reload, Save
  fields.py     in-form reactions that save nothing (row moves, thumbnail, hint and chance lines)
  sidebar.py    block browser: search / filter, Enable shown / Disable shown
  tools.py      "More actions": Duplicate, Rename, Delete, Rename category, Restore, Health
  fromlora.py   "Create from LoRA" (section 47): LoRA preview, "Put into form" (via form.switch)
  inbox.py      LoRA draft inbox inside "Create from LoRA" (section 47 step 3): first-scan question, tiles,
                Open next (via fromlora.put), Dismiss / Dismiss all shown / Restore
  refresh.py    list / choices refreshes after saved data changed
  common.py     queue settings, form signal / generation counters, out(), small shared helpers
  help_text.py  the "How it works" text

Data flow: layout.build() returns the components; handlers are plain functions that only see values
and return values in the order of a groups.py list (common.out() fills "only these outputs" responses
by key); wiring.wire() connects the two via Components.pick(keys).
"""
import gradio as gr

from . import layout, wiring
from .common import guard_all


def build_tab():
    with gr.Blocks(analytics_enabled=False) as tab:
        c = layout.build()
        wiring.wire(c)
    # Section 49 A: an unreadable blocks.json gives "⚠ <message>" in the status line, not a traceback.
    guard_all(tab, c.status)
    return tab


def set_lora_source(root=None, aliases=None):
    """Section 47: the LoRA folder and Forge's {stem: alias} table (values or callables, read at call time) for
    "Create from LoRA". Call before build_tab(); see pb_core.lora_draft.set_source."""
    from .. import lora_draft
    lora_draft.set_source(root, aliases)


def set_couple_source(installed=None, marker=None):
    """Design notes 54.10 item 2: callables (or values) read when "Check all blocks" runs: whether the
    couple_lines notes apply (Forge Couple installed AND the integration setting on), and the "Region marker in
    blocks" setting. Unset -> no couple_lines notes."""
    from . import tools
    tools.set_couple_source(installed, marker)
