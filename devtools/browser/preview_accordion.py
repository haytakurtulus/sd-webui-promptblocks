"""Standalone preview of the txt2img accordion on a real Gradio page (design notes section 42).

Imports the real scripts/promptblocks.py with stand-ins for WebUI's `modules`, renders its ui() and adds:
  - a Generate-like button: its handler gets the Script's args (what Script.process() would receive) and
    writes them as JSON into #pa_args;
  - "paste" buttons that set the Block seed field from Python like Forge's infotext paste does
    (gr.update(value=...), show_progress=False), with that field as the only output.
Run with Forge's venv Python. Does not start Forge. Storage points to a scratch folder BEFORE the script is
imported and gets a fixed block set, so the first-start seeding does nothing and the real data/ is never read.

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
with open(storage.DATA_FILE, "w", encoding="utf-8") as _f:
    json.dump({"version": 1, "blocks": {n: {"category": "PChar", "text": n + " text"}
                                        for n in ("saber", "rin", "sakura")}}, _f)

# Stand-ins for the parts of WebUI's `modules` that scripts/promptblocks.py uses.
APP_STARTED = []
_modules, _scripts, _callbacks, _shared = (types.ModuleType(n) for n in (
    "modules", "modules.scripts", "modules.script_callbacks", "modules.shared"))
_scripts.Script = type("Script", (), {})
_scripts.AlwaysVisible = object()
_callbacks.on_app_started = APP_STARTED.append
_callbacks.on_ui_settings = _callbacks.on_ui_tabs = lambda fn: None
_shared.opts = types.SimpleNamespace()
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

with gr.Blocks(css=CSS, head=HEAD, analytics_enabled=False, title="PromptBlocks accordion preview") as demo:
    gr.Textbox(label="Prompt", elem_id="txt2img_prompt", lines=3)
    with gr.Column(elem_id="txt2img_script_container"):
        _args = _script.PromptBlocksScript().ui(False)
    _out = gr.Textbox(label="args", elem_id="pa_args")
    gr.Button("Generate", elem_id="pa_generate").click(lambda *a: json.dumps(list(a)), inputs=_args, outputs=_out)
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
