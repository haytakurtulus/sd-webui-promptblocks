"""Standalone preview of the PromptBlocks management tab (the real `pb_core.ui.build_tab()`).

Run with Forge's venv Python (it has gradio 4.40). Does not start Forge. Uses a scratch data folder below
the system temp folder (devenv.PREVIEW_DATA), never the extension's real data/: `storage.DATA_FILE` /
`THUMB_DIR` are pointed there BEFORE `pb_core.ui` is imported, and the scratch folder is recreated with a
fixed block set on every start (unless `--keep`).

Usage: python preview_tab.py [port] [--keep]      (port default: PB_TAB_PORT or 7999)

Opt-in environment variables (investigation / reproduction aids):
  PB_EXT=<folder>       serve another copy of the extension code (e.g. an older checkout)
  PB_SLOW_SAVE=<s>      every storage.save_blocks call sleeps this long first (busy Forge / slow disk)
  PB_SLOW_ALL=<s>       every tab handler sleeps this long first (each queued round trip is slow)
  PB_LOG=1              log every handler call (inputs / outputs, duration) to stderr
  PB_NO_STALE=1         switch the stale-form check off (guard.is_stale), to show what it prevents
  PB_FULL_PROGRESS=1    undo show_progress="hidden" of the background refreshes
  PB_NO_GROUP=1         undo the shared concurrency group (one group per function, Gradio's default)
  PB_EXTRA_BLOCKS=<json> extra blocks merged into the fixed scratch block set (a JSON object name -> block)
  PB_BROKEN_BLOCKS=1    start with an unreadable blocks.json (section 49 A); the valid fixed set is a backup
  PB_FAKE_COUPLE=<sep>  put a minimal Forge Couple separator box (#forge_couple_t2i .fc_separator input, value
                        <sep>; "-" = empty) into the other tab, for the "Creates N Forge Couple region lines"
                        warning (design notes 54.7, scenario_couple_lines)
  PB_REGION_MARKER=<w>  the "Region marker in blocks" setting the couple_lines route uses (default: unset)
  PB_COUPLE_INTEGRATION=0  the "Forge Couple integration" setting off for the couple_lines route (default: on)
  PB_COUPLE_CATEGORIES=<list>  the "Categories with Forge Couple settings" setting (comma list) in GET
                        /promptblocks/blocks (section 56 step 3, scenario_couple_panel; default: empty)
"""
import json
import os
import sys

sys.dont_write_bytecode = True
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

import devenv  # noqa: E402

EXT = os.path.abspath(os.environ.get("PB_EXT") or str(devenv.EXT_ROOT))
SCRATCH = str(devenv.PREVIEW_DATA)
sys.path.insert(0, EXT)

KEEP = "--keep" in sys.argv
PORT = int(next((a for a in sys.argv[1:] if a.isdigit()), str(devenv.TAB_PORT)))
# Fail before importing gradio (slow) if the port is taken: never serve on top of someone else's server.
devenv.require_free_port(PORT, "tab preview, PB_TAB_PORT", grace=0)

import gradio as gr  # noqa: E402

from pb_core import storage  # noqa: E402

storage.DATA_FILE = os.path.join(SCRATCH, "blocks.json")
storage.THUMB_DIR = os.path.join(SCRATCH, "thumbs")


def _assert_scratch():
    for real in {str(devenv.EXT_ROOT), EXT}:
        for p in (storage.DATA_FILE, storage.THUMB_DIR, storage.backup_dir(), storage.tile_cache_dir()):
            assert not devenv.is_inside(p, real), "scratch path %s is inside the extension folder %s" % (p, real)
    assert devenv.is_inside(storage.DATA_FILE, devenv.SCRATCH_ROOT), storage.DATA_FILE


_assert_scratch()
if KEEP:
    devenv.scratch_dir(SCRATCH)
else:
    devenv.wipe_scratch_dir(SCRATCH)
    with open(storage.DATA_FILE, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "blocks": {
            "saber": {
                "category": "PCharacter", "text": "1girl, saber (fate), blonde hair, green eyes",
                "lora": "<lora:saber_v2:0.8>",
                "subs": [
                    {"name": "armor", "text": "silver armor, gauntlets", "mode": "include", "slot": "outfit"},
                    {"name": "dress", "text": "blue dress", "mode": "include", "slot": "outfit"},
                    {"name": "sword", "text": "holding sword", "mode": "random", "slot": None},
                ],
            },
            "rin": {"category": "PCharacter", "text": "1girl, tohsaka rin, twintails", "weight": 3},
            "sakura": {"category": "PCharacter", "text": "1girl, matou sakura", "active": False},
            "swimsuit": {"category": "Clothes", "text": "swimsuit", "slot": "outfit"},
            "runscene": {"category": "PPose", "text": "running, motion blur, ~saber"},
            **json.loads(os.environ.get("PB_EXTRA_BLOCKS") or "{}"),
        }}, f, indent=2)

    from PIL import Image, ImageDraw
    img = Image.new("RGB", (256, 256), (40, 20, 60))
    d = ImageDraw.Draw(img)
    d.ellipse((48, 40, 208, 200), fill=(230, 190, 160))
    d.rectangle((40, 30, 216, 90), fill=(30, 20, 20))
    storage.save_thumb("rin", img)

if os.environ.get("PB_BROKEN_BLOCKS") and not KEEP:
    # Section 49 A (scenario_broken_file): the fixed block set becomes the newest backup, then blocks.json is
    # replaced by a truncated (invalid) JSON text.
    storage.backup_current()
    with open(storage.DATA_FILE, "wb") as f:
        f.write(b'{"version": 1, "blocks": {\n  "saber": {"category": "PCharacter",\n')

if os.environ.get("PB_SLOW_SAVE"):
    # Reproduction aid (design notes 23a fix 6): make every save slow, like a busy Forge / slow disk.
    import time as _time
    _orig_save = storage.save_blocks

    def _slow_save(*a, **k):
        _time.sleep(float(os.environ["PB_SLOW_SAVE"]))
        return _orig_save(*a, **k)

    storage.save_blocks = _slow_save

from pb_core import ui  # noqa: E402

LORA_DIR = os.path.join(SCRATCH, "loras")
# Fake LoRA files for the Civitai buttons (section 48) and "Create from LoRA" (section 47): relative path without
# ".safetensors" -> (ss_output_name alias or None, civitai.info content: a dict, raw bytes, or None = no file).
# The first five are the names used by the scenario_lora_links blocks.
FAKE_LORAS = {
    "saber_v2": (None, {"modelId": 111, "id": 222, "model": {"name": "Saber"}}),
    "style_ink": ("InkAlias", {"modelId": 333, "id": 444}),
    "plain lora & co #1": (None, None),
    "broken_info": (None, b"{not json"),
    "zero_ids": (None, {"modelId": 0, "id": 5}),
    # Section 47 (scenario_from_lora): a character with two trigger entries, Forge metadata and a preview image; a
    # stem that exists twice; a file name that looks like HTML (Windows forbids < > in names, so entities).
    "chars/hero_x": (None, {"modelId": 555, "id": 666, "baseModel": "Illustrious",
                            "model": {"name": "Hero X", "type": "LORA", "tags": ["character"]},
                            "trainedWords": ["hero x, red hair", "school uniform, red hair"]}),
    "chars/twin": (None, None),
    "styles/twin": (None, None),
    "&lt;i&gt;x&lt;i&gt; & 'q'": (None, {"model": {"name": "&lt;b&gt;Bold&lt;/b&gt;", "tags": ["style"]},
                                          "trainedWords": ["&lt;u&gt;ink&lt;/u&gt;"]}),
}
# Extra sidecar files of some fake LoRAs: Forge's user metadata (<stem>.json) and a preview image (size, colour).
FAKE_LORA_JSON = {"chars/hero_x": {"preferred weight": 0.7, "activation text": ""}}
FAKE_LORA_PREVIEW = {"chars/hero_x": ((300, 450), (40, 170, 90))}


def _fake_loras():
    """Write the fake LoRA folder (always fresh) and index it like Forge's networks.process_network_files
    (every file below the folder): (available {stem: path}, aliases {stem and alias: path}, forbidden
    {lower-case alias: 1})."""
    import struct
    from PIL import Image
    from pb_core import lora_info
    devenv.wipe_scratch_dir(LORA_DIR)
    for rel, (alias, info) in FAKE_LORAS.items():
        base = os.path.join(LORA_DIR, *rel.split("/"))
        os.makedirs(os.path.dirname(base), exist_ok=True)
        header = {"w": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}
        if alias:
            header["__metadata__"] = {"ss_output_name": alias}
        data = json.dumps(header).encode("utf-8")
        with open(base + ".safetensors", "wb") as f:
            f.write(struct.pack("<Q", len(data)) + data + b"\x00\x00")
        if info is not None:
            with open(base + ".civitai.info", "wb") as f:
                f.write(info if isinstance(info, bytes) else json.dumps(info).encode("utf-8"))
        if rel in FAKE_LORA_JSON:
            with open(base + ".json", "w", encoding="utf-8") as f:
                json.dump(FAKE_LORA_JSON[rel], f)
        if rel in FAKE_LORA_PREVIEW:
            size, colour = FAKE_LORA_PREVIEW[rel]
            Image.new("RGB", size, colour).save(base + ".preview.png")
    available, aliases, forbidden = {}, {}, {"none": 1, "Addams": 1}
    for dirpath, _, filenames in sorted(os.walk(LORA_DIR)):
        for fn in sorted(filenames):
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in (".pt", ".ckpt", ".safetensors"):
                continue
            path = os.path.join(dirpath, fn)
            meta, _ = lora_info.read_header(path)
            alias = (meta or {}).get("ss_output_name") or stem
            available[stem] = path
            if alias in aliases:
                forbidden[alias.lower()] = 1
            aliases[stem] = path
            aliases[alias] = path
    return available, aliases, forbidden


# No Forge here, so no networks tables and no --lora-dir: the fake folder, indexed the way Forge does, is handed
# to the real code (section 48 route below, section 47 through the tab's injection point).
_LORA_TABLES = _fake_loras()
# {stem: alias} as scripts/promptblocks.py lora_aliases() builds it from Forge's available_networks.
_LORA_ALIASES = {stem: next((a for a, path in _LORA_TABLES[1].items() if path == p and a != stem), stem)
                 for stem, p in _LORA_TABLES[0].items()}
ui.set_lora_source(LORA_DIR, _LORA_ALIASES)

_assert_scratch()

with open(os.path.join(EXT, "style.css"), encoding="utf-8") as f:
    CSS = f.read()
# The extension's javascript/*.js in Forge's load order, one <script> each (as Forge does).
JS_TAGS = ""
for _path in devenv.extension_js_files(EXT):
    with open(_path, encoding="utf-8") as f:
        JS_TAGS += "<script>\n" + f.read().replace("</script>", "<\\/script>") + "\n</script>\n"

# Minimal stand-ins for the two WebUI globals the extension's JS uses, plus an event counter for the
# scenarios' condition waits (scenario_lib.idle): window.__pb.sent = Gradio events sent (POST
# /queue/join), .done = events finished ("process_completed" on the /queue/data stream, or a failed
# join), .last = time of the last queue activity. The page is idle when sent == done and nothing happened
# for a short while (a chained .then step is sent right after its predecessor finished).
HEAD = """<script>
window.__errors = [];
window.addEventListener("error", e => window.__errors.push(String(e.message)));
window.addEventListener("unhandledrejection", e => window.__errors.push("rejection: " + e.reason));
window.__pb = { sent: 0, done: 0, last: performance.now(), joining: 0, ids: {}, log: [] };
(function () {
    const pb = window.__pb, f0 = window.fetch.bind(window);
    const touch = () => { pb.last = performance.now(); };
    // An event counts as done when its event_id got "process_completed" (or its join failed). Ids are
    // matched, so a message for an unknown / repeated id cannot make the page look idle too early.
    const recount = () => { pb.done = pb.sent - pb.joining - Object.values(pb.ids).filter(v => !v).length; };
    function completed(id) {
        if (id in pb.ids) pb.ids[id] = true; else pb.early = Object.assign(pb.early || {}, { [id]: true });
        recount();
    }
    async function watchStream(body) {
        const reader = body.getReader(), dec = new TextDecoder();
        let buf = "";
        for (;;) {
            const { value, done } = await reader.read();
            if (done) return;
            buf += dec.decode(value, { stream: true });
            let i;
            while ((i = buf.indexOf("\\n")) >= 0) {
                const line = buf.slice(0, i).trim();
                buf = buf.slice(i + 1);
                if (!line.startsWith("data:")) continue;
                touch();
                try {
                    const m = JSON.parse(line.slice(5));
                    if (m.msg === "process_completed" && m.event_id) completed(m.event_id);
                } catch (e) {}
            }
        }
    }
    window.fetch = async function (input, init) {
        const url = String((input && input.url) || input);
        const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
        const join = url.includes("/queue/join");
        if (join) { pb.sent++; pb.joining++; recount(); touch(); }
        let r;
        try { r = await f0(input, init); } catch (e) { if (join) { pb.joining--; recount(); touch(); } throw e; }
        if (join) {
            let id = null;
            try { id = (await r.clone().json()).event_id || null; } catch (e) {}
            pb.joining--;
            if (id && r.ok) pb.ids[id] = !!(pb.early && pb.early[id]);
            recount();
            touch();
        }
        if (url.includes("/queue/data") && method === "GET" && r.body) {
            const [a, b] = r.body.tee();
            watchStream(b).catch(() => {});
            return new Response(a, { status: r.status, statusText: r.statusText, headers: r.headers });
        }
        return r;
    };
})();
function gradioApp() { return document; }
function onUiLoaded(fn) {
    const t = setInterval(() => {
        if (document.querySelector("#pb_save_btn")) { clearInterval(t); fn(); }
    }, 200);
}
</script>
""" + JS_TAGS

tab = ui.build_tab()
if os.environ.get("PB_LOG"):
    # Investigation aid (design notes 24 item 2): log every handler call with a short view of its inputs
    # and outputs to stderr. Lives here (developer tooling), not in ui.py.
    import functools as _ft
    import time as _t

    def _short(v):
        s = repr(v)
        if "PIL" in s or "Image" in type(v).__name__:
            return "<img>"
        return s if len(s) < 60 else s[:57] + "..."

    def _wrap(fn):
        @_ft.wraps(fn)
        def inner(*a, **k):
            t0 = _t.time()
            out = fn(*a, **k)
            o = out if isinstance(out, tuple) else (out,)
            sys.stderr.write("%.3f %-22s %4.0fms in=%s out=%s\n" % (
                t0 % 1000, fn.__name__, (_t.time() - t0) * 1000, [_short(x) for x in a[:8]],
                [_short(x) for x in o if not (isinstance(x, dict) and x == {"__type__": "update"})][:14]))
            sys.stderr.flush()
            return out
        return inner

    for _f in tab.fns.values():
        if _f.fn is not None:
            _f.fn = _wrap(_f.fn)
if os.environ.get("PB_SLOW_ALL"):
    # Reproduction aid (design notes 24 item 2): every handler takes this many extra seconds, like a
    # busy Forge where each queued round trip is slow.
    import functools as _ft2
    import time as _t2

    def _slow(fn):
        @_ft2.wraps(fn)
        def inner(*a, **k):
            _t2.sleep(float(os.environ["PB_SLOW_ALL"]))
            return fn(*a, **k)
        return inner

    for _f in tab.fns.values():
        if _f.fn is not None:
            _f.fn = _slow(_f.fn)
if os.environ.get("PB_NO_STALE"):
    # Test aid (23a fix 6): switch the stale-form check off, to show what it prevents.
    from pb_core import guard as _guard
    _guard.is_stale = lambda seen, current: False
if os.environ.get("PB_FULL_PROGRESS"):
    # Test aid (23a fix 6): undo show_progress="hidden" of the background refreshes.
    for _f in tab.fns.values():
        _f.show_progress = "full"
if os.environ.get("PB_NO_GROUP"):
    # Test aid (23a fix 6): undo the shared concurrency group (Gradio's default: one group per
    # function), to check that the stale-Save guard alone keeps the form intact.
    for _f in tab.fns.values():
        _f.concurrency_id = str(id(_f.fn))
        _f.concurrency_limit = "default"
with gr.Blocks(css=CSS, head=HEAD, analytics_enabled=False, title="PromptBlocks tab preview") as demo:
    with gr.Tabs():
        with gr.Tab("PromptBlocks", elem_id="tab_promptblocks_tab"):
            tab.render()
        with gr.Tab("Other tab", elem_id="tab_other"):
            gr.Markdown("Another tab (to check the floating Save hides).")
            if os.environ.get("PB_FAKE_COUPLE"):
                # Design notes 54.7: only the element promptblocks_30_tab.js reads (Couple's "Couple Separator"
                # textbox in its txt2img accordion, a single-line <input>); a plain input the scenario edits.
                _sep = os.environ["PB_FAKE_COUPLE"]
                gr.HTML('<div id="forge_couple_t2i"><div class="fc_separator"><input type="text" value="%s">'
                        '</div></div>' % ("" if _sep == "-" else _sep.replace("&", "&amp;").replace('"', "&quot;")))

if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=PORT, show_api=False, inbrowser=False,
                allowed_paths=[SCRATCH, EXT], prevent_thread_lock=True)

    from fastapi import HTTPException
    from fastapi.responses import FileResponse
    from pb_core import parser
    try:
        from pb_core import api
    except ImportError:  # PB_EXT = a checkout older than section 44: this checkout's route body over its modules
        import importlib.util
        _spec = importlib.util.spec_from_file_location("pb_core.api", str(devenv.EXT_ROOT / "pb_core" / "api.py"))
        api = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(api)

    if hasattr(api, "set_couple_categories_source"):
        # Section 56 step 3: the "Categories with Forge Couple settings" setting from PB_COUPLE_CATEGORIES (read per
        # request, as scripts/promptblocks.py reads shared.opts).
        from pb_core import couple_switch as _cs
        api.set_couple_categories_source(lambda: _cs.parse_categories(os.environ.get("PB_COUPLE_CATEGORIES", "")))

    @demo.app.get("/promptblocks/blocks")
    def get_blocks():
        # Same body as scripts/promptblocks.py get_blocks (section 49 A: an unreadable blocks.json -> "error").
        if hasattr(api, "blocks_body"):
            return api.blocks_body()
        return api.blocks_response(storage.load_blocks())

    # Section 48: no Forge here, so no networks.available_networks: a fake LoRA folder in the scratch data
    # (see _fake_loras) indexed the way Forge's process_network_files does, resolved by the real pure code.
    from pydantic import BaseModel
    from pb_core import lora_info

    class LoraLinksRequest(BaseModel):
        names: list = []

    @demo.app.post("/promptblocks/lora_links")
    def lora_links(req: LoraLinksRequest):
        # Same body as scripts/promptblocks.py lora_links.
        return lora_info.lora_links(req.names, lora_info.forge_resolver(*_LORA_TABLES))

    from typing import Optional
    try:
        from pb_core import couple_hint
    except ImportError:  # PB_EXT = a checkout older than design notes 54.7 step 5: no route
        couple_hint = None

    class CoupleLinesRequest(BaseModel):
        separator: Optional[str] = None
        text: str = ""
        subs: list = []

    if couple_hint is not None:
        @demo.app.post("/promptblocks/couple_lines")
        def couple_lines(req: CoupleLinesRequest):
            # Same body as scripts/promptblocks.py couple_lines; the marker setting from PB_REGION_MARKER.
            return couple_hint.hint_response(req.separator, req.text, req.subs,
                                             marker=os.environ.get("PB_REGION_MARKER") or None,
                                             enabled=os.environ.get("PB_COUPLE_INTEGRATION", "1") != "0")

    from pb_core import lora_inbox

    @demo.app.get("/promptblocks/lora_inbox")
    def lora_inbox_count():
        # Same body as scripts/promptblocks.py lora_inbox_count (section 47 step 3), over the fake folder.
        return lora_inbox.count_now(LORA_DIR, _LORA_ALIASES)

    @demo.app.get("/promptblocks/thumb/{name}")
    def get_thumb(name: str):
        # Same as scripts/promptblocks.py get_thumb.
        if not parser.is_valid_name(name) or not os.path.exists(storage.thumb_path(name)):
            raise HTTPException(status_code=404)
        return FileResponse(storage.thumb_path(name), media_type="image/webp")

    print("tab preview on http://127.0.0.1:%d/ (data: %s)" % (PORT, SCRATCH), flush=True)
    import time
    while True:
        time.sleep(3600)
