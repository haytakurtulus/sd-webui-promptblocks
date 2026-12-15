"""Standalone preview of the txt2img accordion on a real Gradio page (design notes section 42).

Imports the real scripts/promptblocks.py with stand-ins for WebUI's `modules`, renders its ui() and adds:
  - a Generate-like button: its handler gets the Script's args (what Script.process() would receive) and
    writes them as JSON into #pa_args;
  - "paste" buttons that set the Block seed field from Python like Forge's infotext paste does
    (gr.update(value=...), show_progress=False), with that field as the only output.
Run with Forge's venv Python. Does not start Forge. Storage points to a scratch folder BEFORE the script is
imported and gets a fixed block set, so the first-start seeding does nothing and the real data/ is never read.

Section 53: with PB_COUPLE=1 the page also has Forge Couple-like and ADetailer-like widgets (the same Gradio
components, labels, elem_ids and classes as sd-forge-couple's lib_couple/ui.py and ADetailer's aaaaaa/ui.py),
the "Forge Couple integration" setting starts on, a button flips it (#pa_couple_setting), two blocks carry
ADetailer texts, a block "cape" has a block slot (per-region occupied slots) and a block "duo" carries a
per-block Forge Couple setting (section 56).
Section 54 P6: with PB_AD_BLOCKS=1 (and no PB_COUPLE) the two blocks carry the same ADetailer texts on a page
WITHOUT Couple / ADetailer widgets (the accordion's own "Add ADetailer text" checkbox alone).

Usage: python preview_accordion.py [port]      (port default: PB_TAB_PORT or 7999)
"""
import importlib.util
import json
import os
import sys
import types

sys.dont_write_bytecode = True
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

import devenv  # noqa: E402

EXT = str(devenv.EXT_ROOT)
SCRATCH = str(devenv.SCRATCH_ROOT / "accordion_data")
sys.path.insert(0, EXT)
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else devenv.TAB_PORT
devenv.require_free_port(PORT, "accordion preview, PB_TAB_PORT", grace=0)

import gradio as gr  # noqa: E402

from pb_core import storage  # noqa: E402

storage.DATA_FILE = os.path.join(SCRATCH, "blocks.json")
storage.THUMB_DIR = os.path.join(SCRATCH, "thumbs")
for _p in (storage.DATA_FILE, storage.THUMB_DIR, storage.backup_dir(), storage.tile_cache_dir()):
    assert devenv.is_inside(_p, devenv.SCRATCH_ROOT), _p
devenv.wipe_scratch_dir(SCRATCH)
COUPLE = os.environ.get("PB_COUPLE") == "1"
AD_BLOCKS = COUPLE or os.environ.get("PB_AD_BLOCKS") == "1"
_BLOCKS = {n: {"category": "PChar", "text": n + " text"} for n in ("saber", "rin", "sakura")}
if AD_BLOCKS:
    _BLOCKS["saber"]["adetailer"] = ["blue eyes", "", "", ""]
    _BLOCKS["rin"]["adetailer"] = ["green eyes", "", "", ""]
if COUPLE:
    _BLOCKS["cape"] = {"category": "PItem", "text": "cape", "slot": "Back"}  # occupies a slot (review fix 2)
    # Section 56 step 2: a multi-line pose with a per-block Forge Couple setting (On, First Line).
    _BLOCKS["duo"] = {"category": "PPose", "text": "2girls\n~saber\n~rin",
                      "couple": {"enable": True, "direction": "horizontal", "background": "first",
                                 "background_weight": 0.5}}
with open(storage.DATA_FILE, "w", encoding="utf-8") as _f:
    json.dump({"version": 1, "blocks": _BLOCKS}, _f)

# Stand-ins for the parts of WebUI's `modules` that scripts/promptblocks.py uses.
APP_STARTED = []
_modules, _scripts, _callbacks, _shared = (types.ModuleType(n) for n in (
    "modules", "modules.scripts", "modules.script_callbacks", "modules.shared"))
_scripts.Script = type("Script", (), {})
_scripts.AlwaysVisible = object()
_callbacks.on_app_started = APP_STARTED.append
_callbacks.on_ui_settings = _callbacks.on_ui_tabs = lambda fn: None
_shared.opts = types.SimpleNamespace()
if COUPLE:
    _shared.opts.promptblocks_couple = True
_modules.scripts, _modules.script_callbacks, _modules.shared = _scripts, _callbacks, _shared
for _m in (_modules, _scripts, _callbacks, _shared):
    sys.modules[_m.__name__] = _m

_spec = importlib.util.spec_from_file_location("promptblocks_script",
                                               os.path.join(EXT, "scripts", "promptblocks.py"))
_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_script)

CSS = ""
for _css in (devenv.FORGE_ROOT / "style.css", devenv.EXT_ROOT / "style.css"):  # Forge's order
    if _css.is_file():
        CSS += _css.read_text(encoding="utf-8") + "\n"
JS_TAGS = ""
for _path in devenv.extension_js_files(EXT):
    with open(_path, encoding="utf-8") as _f:
        JS_TAGS += "<script>\n" + _f.read().replace("</script>", "<\\/script>") + "\n</script>\n"

HEAD = """<script>
window.__errors = [];
window.addEventListener("error", e => window.__errors.push(String(e.message)));
window.addEventListener("unhandledrejection", e => window.__errors.push("rejection: " + e.reason));
function gradioApp() { return document; }
function onUiLoaded(fn) {
    const t = setInterval(() => {
        if (document.querySelector("#pb_create_row_txt2img")) { clearInterval(t); fn(); }
    }, 200);
}
</script>
""" + JS_TAGS

def couple_widgets(m="t2i"):
    """Forge Couple's Regions widgets as built by sd-forge-couple lib_couple/ui.py couple_ui (txt2img: no
    Tiles tab): same components, labels, values, elem_id and elem_classes, plus its "Common Prompts"
    checkboxes (other labels in the same accordion). interactive=True: in Forge they are script inputs (Gradio
    renders a component that is no event input as disabled)."""
    with gr.Accordion(label="Forge Couple", elem_id=f"forge_couple_{m}", open=False):
        with gr.Row():
            with gr.Column(elem_classes="fc-checkbox", scale=2):
                gr.Checkbox(False, label="Enable", interactive=True)
                gr.Checkbox(True, label="Compatibility", interactive=True)
            gr.Radio(["Basic", "Advanced", "Mask"], label="Region Assignment", value="Basic", scale=3,
                     interactive=True)
            gr.Textbox(value="", label="Couple Separator", lines=1, max_lines=1, placeholder="\\n",
                       elem_classes="fc_separator", scale=1, interactive=True)
        with gr.Group(visible=True, elem_classes="fc_bsc"):
            with gr.Row():
                gr.Radio(["Horizontal", "Vertical"], label="Tile Direction", value="Horizontal", scale=2,
                         interactive=True)
                gr.Group(visible=False, elem_classes="fc_placeholder")
                gr.Radio(["None", "First Line", "Last Line"], label="Global Effect", value="None", scale=3,
                         elem_classes="fc_global_effect", interactive=True)
                gr.Slider(minimum=0.1, maximum=1.0, step=0.1, value=0.5, label="Global Effect Weight", scale=1,
                          interactive=False)
        with gr.Accordion(label="Common Prompts", elem_id=f"forge_couple_cmp_{m}", open=False):
            with gr.Row():
                gr.Radio(("off", "{ }", "< >"), label="Syntax", value="{ }", scale=3, interactive=True)
                gr.Checkbox(True, label="Include Definitions in Prompt", scale=3)
                gr.Checkbox(False, label="Debug", scale=1)


def adetailer_widgets(tab="txt2img"):
    """ADetailer's global Enable and 1st tab as built by ADetailer aaaaaa/ui.py (adui / one_ui_group) inside
    Forge's InputAccordion (modules/ui_components.py: a hidden gr.Checkbox "<id>-checkbox" + the accordion)."""
    eid = lambda item: f"script_{tab}_adetailer_{item}"  # noqa: E731
    gr.Checkbox(False, visible=False, elem_id=eid("ad_main_accordion") + "-checkbox", label="ADetailer")
    with gr.Accordion(label="ADetailer", elem_id=eid("ad_main_accordion"), open=False,
                      elem_classes=["input-accordion"]):
        gr.Checkbox(label="Enable this tab (1st)", value=True, elem_id=eid("ad_tab_enable"), interactive=True)
        gr.Dropdown(label="ADetailer detector", choices=["face_yolov8n.pt", "hand_yolov8n.pt", "None"],
                    value="face_yolov8n.pt", type="value", elem_id=eid("ad_model"), interactive=True)
        gr.Textbox(value="", label="ad_prompt", show_label=False, lines=3, elem_id=eid("ad_prompt"), interactive=True,
                   placeholder="ADetailer prompt\nIf blank, the main prompt is used.")


def flip_couple_setting():
    _shared.opts.promptblocks_couple = not getattr(_shared.opts, "promptblocks_couple", False)
    return str(_shared.opts.promptblocks_couple)


with gr.Blocks(css=CSS, head=HEAD, analytics_enabled=False, title="PromptBlocks accordion preview") as demo:
    gr.Textbox(label="Prompt", elem_id="txt2img_prompt", lines=3)
    with gr.Column(elem_id="txt2img_script_container"):
        _args = _script.PromptBlocksScript().ui(False)
    _out = gr.Textbox(label="args", elem_id="pa_args")
    gr.Button("Generate", elem_id="pa_generate").click(lambda *a: json.dumps(list(a)), inputs=_args, outputs=_out)
    if COUPLE:
        couple_widgets()
        adetailer_widgets()
        gr.Button("flip couple setting", elem_id="pa_couple_setting").click(
            flip_couple_setting, outputs=[gr.Textbox(elem_id="pa_couple_setting_value")])
    for _v in (0, 77, -1):
        gr.Button("paste %d" % _v, elem_id="pa_paste_" + ("m1" if _v < 0 else str(_v))).click(
            (lambda v: lambda: gr.update(value=float(v)))(_v), outputs=[_args[0]], show_progress=False)

if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=PORT, show_api=False, inbrowser=False,
                prevent_thread_lock=True)
    for _cb in APP_STARTED:
        _cb(demo, demo.app)  # the real /promptblocks/* routes
    print("accordion preview on http://127.0.0.1:%d/ (data: %s)" % (PORT, SCRATCH), flush=True)
    import time
    while True:
        time.sleep(3600)
