// PromptBlocks management tab helpers: Ctrl+S / Ctrl+Enter, tooltips, toast, "modified" marker, loaded-tile
// highlight (design notes section 29), sub-block row classes by mode (section 37 C), dimmed inactive tiles and
// tile hover summaries (section 40; the summaries use PB.core's block data when it is there, nothing else
// needs the other files), Civitai buttons under the LoRA field (section 48), the "Creates N Forge Couple region
// lines" warning (section 54.7), the Forge Couple panel's visibility / dimming (section 56), the "Draft from LoRA"
// banner (section 47), the LoRA draft inbox's tab-button count, tab-open scan and tile tooltips (section 47 step 3);
// promptblocks_90_boot.js registers the shortcut and calls setupManagementTab().
(() => {
    const PB = window.PromptBlocks = window.PromptBlocks || {};

    // ---------- Management tab: Ctrl+S / Ctrl+Enter presses Save ----------

    let saveShortcutBusy = false;

    function onSaveShortcut(e) {
        if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
        if (e.key !== "s" && e.key !== "S" && e.key !== "Enter") return;
        const tab = gradioApp().querySelector("#tab_promptblocks_tab");
        // Only while focus is inside the PromptBlocks tab; everything else is left alone.
        if (!tab || !(e.target instanceof Node) || !tab.contains(e.target)) return;
        const btn = tab.querySelector("#pb_save_btn");
        if (!btn) return;
        e.preventDefault();  // no browser "Save page" dialog
        if (e.repeat || saveShortcutBusy) return;
        saveShortcutBusy = true;
        // Blur first so Gradio commits the field being edited (e.g. a custom dropdown value),
        // then click after a short delay.
        const active = document.activeElement;
        if (active && typeof active.blur === "function") active.blur();
        setTimeout(() => {
            saveShortcutBusy = false;
            btn.click();
        }, 150);
    }

    // ---------- Management tab: tooltips + toast that repeats #pb_status ----------
    // Independent of loadData(): set up even when /promptblocks/blocks cannot be fetched.

    const TOAST_MS = 4000;
    const TOAST_WARN_MS = 8000;
    const toast = { el: null, timer: null, lastText: "", armed: false, check: null };

    function pbTab() {
        return gradioApp().querySelector("#tab_promptblocks_tab");
    }

    function tabVisible() {
        const tab = pbTab();
        return !!tab && tab.getClientRects().length > 0;
    }

    function hideToast() {
        if (!toast.el) return;
        clearTimeout(toast.timer);
        toast.el.classList.remove("pb-toast-show");
    }

    function showToast(text) {
        if (!toast.el || !text || !tabVisible()) return hideToast();
        const warn = /^(⚠|Not saved|Invalid)/.test(text);
        toast.el.textContent = text;
        toast.el.classList.toggle("pb-toast-warn", warn);
        toast.el.classList.add("pb-toast-show");
        clearTimeout(toast.timer);
        toast.timer = setTimeout(hideToast, warn ? TOAST_WARN_MS : TOAST_MS);
    }

    function statusText(status) {
        // Rendered Markdown only (span.md), not the loading indicator Gradio adds while pending.
        const md = status.querySelector(".md") || status.querySelector(".prose");
        return ((md || status).textContent || "").trim();
    }

    function statusPending(status) {
        // Gradio's status tracker (.wrap) loses its "hide" class while the event is running.
        return !!status.querySelector(".wrap:not(.hide)");
    }

    function setupToast() {
        const tab = pbTab();
        const status = gradioApp().querySelector("#pb_status");
        if (!tab || !status) {
            console.warn("[PromptBlocks] management tab / status not found; no toast");
            return;
        }
        toast.el = document.createElement("div");
        toast.el.className = "pb-toast";
        toast.el.setAttribute("role", "status");
        toast.el.title = "Click to dismiss";
        toast.el.addEventListener("click", hideToast);
        // Inside the tab: hidden together with it when another Forge tab is shown.
        tab.appendChild(toast.el);

        const check = () => {
            if (statusPending(status)) return;
            const text = statusText(status);
            if (!text) {
                toast.lastText = "";
                toast.armed = false;
                return hideToast();
            }
            // Same text again (e.g. saving the same block twice) is shown only after a Save click.
            if (text !== toast.lastText || toast.armed) {
                toast.lastText = text;
                toast.armed = false;
                showToast(text);
            }
        };
        let debounce = null;
        new MutationObserver(() => {
            clearTimeout(debounce);
            debounce = setTimeout(check, 80);
        }).observe(status, {
            childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["class"],
        });
        for (const id of ["pb_save_btn", "pb_save_fab"]) {
            const btn = gradioApp().querySelector(`#${id}`);
            if (btn) btn.addEventListener("click", () => { toast.armed = true; });
        }
    }

    // ---------- Management tab: "modified" marker on the Save buttons (design notes sections 20, 26) ----------
    // Cosmetic only; the server decides "modified" itself when a block switch auto-saves. Set by user edits
    // inside the form column (#pb_left) or the form's Forge Couple panel (#pb_couple_acc, in the block browser
    // column) and by "dirty N" signals; cleared by "clean N" signals. The signal element #pb_form_epoch is
    // rewritten by the server whenever a block is loaded, saved, reloaded or the form blanked ("clean N"), or
    // when a handler changed the form itself, e.g. Duplicate or a thumbnail ("dirty N"). A refused switch sends
    // no signal: the form keeps its changes, and the marker stays.

    // Calls onChange(text) whenever the form signal element gets a new non-empty data-pb-form value ("clean N" /
    // "dirty N"). Reads only the data attribute: the element's text also contains Gradio's loading indicator
    // while an event runs.
    function watchFormSignal(signal, onChange) {
        const signalValue = () => {
            const span = signal.querySelector("[data-pb-form]");
            return span ? (span.getAttribute("data-pb-form") || "").trim() : "";
        };
        let last = signalValue();
        new MutationObserver(() => {
            const text = signalValue();
            if (!text || text === last) return;
            last = text;
            onChange(text);
        }).observe(signal, {
            childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["data-pb-form"],
        });
    }

    function setSaveDirty(on) {
        for (const id of ["pb_save_btn", "pb_save_fab"]) {
            const btn = gradioApp().querySelector(`#${id}`);
            if (btn) btn.classList.toggle("pb-dirty", on);
        }
    }

    function setupDirtyMarker() {
        const left = gradioApp().querySelector("#pb_left");
        const signal = gradioApp().querySelector("#pb_form_epoch");
        if (!left || !signal) {
            console.warn("[PromptBlocks] form / form signal not found; no Save marker");
            return;
        }
        // Gradio sets field values from the server without DOM events, so every input / change event in
        // the form comes from the user (typed, pasted, or dispatched by a script / automation). The form's
        // Forge Couple panel (#pb_couple_acc) sits in the block browser column, outside #pb_left: it gets the
        // same listeners (never the whole browser column: search / filter / gallery are not form edits).
        const couple = gradioApp().querySelector("#pb_couple_acc");
        if (!couple) console.warn("[PromptBlocks] Forge Couple panel not found; its edits set no Save marker");
        for (const root of couple ? [left, couple] : [left]) {
            root.addEventListener("input", () => setSaveDirty(true), true);
            root.addEventListener("change", () => setSaveDirty(true), true);
            root.addEventListener("mousedown", e => {
                // Choosing an option of a dropdown (Category, Mode, Slot) fires no DOM input event.
                if (e.target instanceof Element && e.target.closest("ul.options li")) setSaveDirty(true);
            }, true);
            root.addEventListener("click", e => {
                if (e.target instanceof Element && e.target.closest(".pb-move-btn")) setSaveDirty(true);
            }, true);
        }

        watchFormSignal(signal, text => {
            const kind = text.split(/\s+/)[0];
            if (kind === "clean") setSaveDirty(false);
            else if (kind === "dirty") setSaveDirty(true);
        });
    }

    // ---------- Management tab: sub-block rows dimmed by mode (design notes section 37 C) ----------
    // Cosmetic only. Each .pb-subrow gets pb-sub-exclude (mode Exclude: the row is dimmed) and pb-sub-nochance
    // (mode Include / Exclude: the % box is dimmed) from its Mode dropdown's shown value (the labels are the
    // capitalised modes). Gradio sets values from the server without DOM events, so besides the user's own
    // input / change / option clicks this runs on form signals and status changes (block load, Reload, the
    // All <mode> buttons, the bulk tool) and in the tile-highlight poll as a safety net. style.css uses only
    // opacity: focus, clicks and typing are never blocked.

    function syncSubRows() {
        for (const dd of gradioApp().querySelectorAll('#pb_subs [id^="pb_sub_mode_"]')) {
            const row = dd.closest(".pb-subrow");
            const input = dd.querySelector("input");
            if (!row || !input) continue;
            const mode = (input.value || "").trim().toLowerCase();
            const exclude = mode === "exclude";
            const nochance = mode !== "random";
            if (row.classList.contains("pb-sub-exclude") !== exclude) row.classList.toggle("pb-sub-exclude", exclude);
            if (row.classList.contains("pb-sub-nochance") !== nochance) row.classList.toggle("pb-sub-nochance", nochance);
        }
    }

    function setupSubRowClasses() {
        const panel = gradioApp().querySelector("#pb_subs");
        if (!panel) {
            console.warn("[PromptBlocks] sub-block panel not found; no row classes");
            return;
        }
        let timer = null;
        const schedule = () => {
            clearTimeout(timer);
            timer = setTimeout(syncSubRows, 60);
        };
        for (const type of ["input", "change", "focusout"]) panel.addEventListener(type, schedule, true);
        panel.addEventListener("mousedown", e => {
            if (e.target instanceof Element && e.target.closest("ul.options li")) schedule();
        }, true);
        for (const id of ["pb_form_epoch", "pb_status"]) {
            const el = gradioApp().querySelector(`#${id}`);
            if (el) new MutationObserver(schedule).observe(el, {
                childList: true, subtree: true, characterData: true, attributes: true,
            });
        }
        syncSubRows();
    }

    // ---------- Management tab: highlight the loaded block's tile (design notes section 21) ----------
    // Cosmetic only, done here instead of the gallery's selected_index: Gradio fires "select" only when
    // that index changes, so a server-side highlight would swallow the next click on the loaded tile. The
    // tile whose caption (block name, optionally followed by " (off)") equals the loaded block gets the class
    // pb-loaded. The source is the Editing line's data-pb-loaded attribute (section 50; the server writes it
    // with loaded_block): a block switch sets it (a refused switch leaves it), New / Delete / Duplicate / Put
    // into form empty it, Save / Rename follow. Re-evaluated on gallery rebuilds, Editing line changes, form
    // signals and status changes, with a slow poll as a safety net.

    // Section 40: inactive tiles are dimmed (class pb-tile-off) and every tile gets a hover summary
    // (title). Inactive = the caption ends with the server's " (off)" suffix (pb_core.browser.INACTIVE_SUFFIX,
    // checked by a pytest against this file), so the dimming never goes stale. The summary comes from
    // pb.data (/promptblocks/blocks), refetched (debounced) when the gallery content, the status line or
    // the form signal changes; without data a tile's title is just its caption.
    const INACTIVE_SUFFIX = " (off)";
    const TITLE_TEXT_CHARS = 160;

    function tileCaption(btn) {
        const img = btn.querySelector("img");
        let cap = img ? img.getAttribute("alt") || "" : "";
        if (!cap) {
            const label = btn.querySelector(".caption-label");
            cap = label ? label.textContent || "" : "";
        }
        return cap.trim();
    }

    function tileName(btn) {
        return tileCaption(btn).split(/\s+/)[0] || "";
    }

    function tileIsOff(btn) {
        return tileCaption(btn).endsWith(INACTIVE_SUFFIX);
    }

    // Multi-line hover summary of one block from pb.data (fields as /promptblocks/blocks sends them).
    function tileTitle(name, off) {
        const core = PB.core;
        const b = core && core.pb.data && core.pb.data.blocks ? core.pb.data.blocks[name] : null;
        if (!b || typeof b !== "object") return name + (off ? INACTIVE_SUFFIX : "");
        const head = [name + (off ? INACTIVE_SUFFIX : "")];
        if (typeof b.category === "string" && b.category) head.push("Category: " + b.category);
        if (typeof b.weight === "number" && b.weight !== 1) head.push("Weight: " + b.weight);
        if (typeof b.slot === "string" && b.slot) head.push("Slot: " + b.slot);
        const lines = [head.join(" · ")];
        const text = typeof b.text === "string" ? b.text.trim() : "";
        if (text) lines.push(text.length > TITLE_TEXT_CHARS ? text.slice(0, TITLE_TEXT_CHARS).trimEnd() + "…" : text);
        if (typeof b.lora === "string" && b.lora) lines.push("LoRA: " + b.lora);
        const subs = Array.isArray(b.subs) ? b.subs.map(s => s && s.name).filter(n => typeof n === "string" && n) : [];
        if (subs.length) lines.push("Sub-blocks: " + subs.join(", "));
        const bans = Array.isArray(b.bans) ? b.bans.filter(t => typeof t === "string" && t.trim()).map(t => t.trim()) : [];
        if (bans.length) lines.push("Bans: " + bans.join(", "));
        return lines.join("\n");
    }

    // The loaded block (section 50): the data-pb-loaded attribute of the "Editing: name" line above the form
    // (#pb_editing, written by the server together with its loaded_block state; "" = a new block). Only our own
    // attribute is read, no Gradio-internal DOM.
    function loadedName(editing) {
        const el = editing.querySelector("[data-pb-loaded]");
        return el ? (el.getAttribute("data-pb-loaded") || "").trim() : "";
    }

    function setupLoadedHighlight() {
        const gallery = gradioApp().querySelector("#pb_gallery");
        const editing = gradioApp().querySelector("#pb_editing");
        if (!gallery || !editing) {
            console.warn("[PromptBlocks] gallery / Editing line not found; no tile highlight");
            return;
        }
        const apply = () => {
            const current = loadedName(editing);
            for (const btn of gallery.querySelectorAll("button.thumbnail-item")) {
                const name = tileName(btn);
                const on = !!current && name === current;
                if (btn.classList.contains("pb-loaded") !== on) btn.classList.toggle("pb-loaded", on);
                const off = tileIsOff(btn);
                if (btn.classList.contains("pb-tile-off") !== off) btn.classList.toggle("pb-tile-off", off);
                const title = tileTitle(name, off);
                if (btn.title !== title) btn.title = title;
            }
        };
        let timer = null;
        const schedule = () => {
            clearTimeout(timer);
            timer = setTimeout(apply, 60);
        };
        // Fresh block data for the hover summaries, at most one request per quiet 400 ms.
        let dataTimer = null;
        const scheduleData = () => {
            clearTimeout(dataTimer);
            dataTimer = setTimeout(() => {
                const core = PB.core;
                if (!core || typeof core.refetchDataFresh !== "function") return;
                // Fresh: a request already running may have been answered before the change. The answer also
                // redraws the open weight chart (section 44, core.onData).
                core.refetchDataFresh().then(schedule, schedule);
            }, 400);
        };
        const onChange = () => {
            schedule();
            scheduleData();
        };
        // Class / title changes are not observed (attributeFilter), so apply() never re-triggers itself.
        new MutationObserver(onChange).observe(gallery, {
            childList: true, subtree: true, attributes: true, attributeFilter: ["src", "alt"],
        });
        for (const id of ["pb_form_epoch", "pb_status"]) {
            const el = gradioApp().querySelector(`#${id}`);
            if (el) new MutationObserver(onChange).observe(el, { childList: true, subtree: true, characterData: true });
        }
        // A new loaded block (tile, New, Save of a new block, Rename, Delete, Restore, ...): highlight only.
        new MutationObserver(schedule).observe(editing, {
            childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["data-pb-loaded"],
        });
        setInterval(() => {
            if (gallery.offsetParent === null) return;
            apply();
            syncSubRows();  // section 37 C: safety net for programmatic Mode updates
        }, 500);
        apply();
        scheduleData();
    }

    // ---------- Management tab: Civitai buttons for the form's LoRAs (design notes section 48) ----------
    // One button per distinct <lora:NAME:...> / <lyco:NAME:...> in the form's CURRENT LoRA field, Text,
    // sub-block texts and ADetailer texts (in that order). POST /promptblocks/lora_links resolves each name
    // like Forge and answers kind "page" (Civitai page), "search" (file found, no usable Civitai info) or
    // "missing" (no such file: disabled button). Gradio sets field values from the server without DOM
    // events, so besides typing (debounced 400 ms) this follows the form signal (#pb_form_epoch: block
    // loaded / switched / New / Reload / Restore / Duplicate), status changes and a slow poll; a request is
    // only sent when the list of names changed (or a block was (re)loaded). Names are user data: text and
    // attributes only, never HTML. Only https://civitai.com/ links are ever put into the page.
    const LORA_NAME_RE = /<(?:lora|lyco):([^:<>\r\n]+)/gi;  // = pb_core.lora_info._LORA_NAME (pytest checks)
    const LORA_LINKS_MAX = 50;  // = pb_core.lora_info.MAX_LINK_NAMES (pytest checks)
    const LORA_LINKS_DEBOUNCE_MS = 400;
    const LORA_LABEL_CHARS = 32;
    const CIVITAI_PREFIX = "https://civitai.com/";
    const LORA_KIND_MARK = { page: "↗", search: "🔍", missing: "⚠" };

    function fieldValue(wrap) {
        const f = wrap ? wrap.querySelector("textarea, input") : null;
        return f && typeof f.value === "string" ? f.value : "";
    }

    function formLoraNames() {
        const app = gradioApp();
        const texts = [fieldValue(app.querySelector("#pb_lora")), fieldValue(app.querySelector("#pb_text"))];
        for (const wrap of app.querySelectorAll('[id^="pb_sub_text_"]')) texts.push(fieldValue(wrap));
        for (const wrap of app.querySelectorAll('[id^="pb_ad_text_"]')) texts.push(fieldValue(wrap));
        const names = [];
        const seen = new Set();
        for (const text of texts) {
            for (const m of text.matchAll(LORA_NAME_RE)) {
                if (seen.has(m[1])) continue;
                seen.add(m[1]);
                names.push(m[1]);
                if (names.length >= LORA_LINKS_MAX) return names;
            }
        }
        return names;
    }

    function loraLabel(name) {
        const chars = [...name];
        return chars.length > LORA_LABEL_CHARS ? chars.slice(0, LORA_LABEL_CHARS - 1).join("") + "…" : name;
    }

    function loraLinkElement(item) {
        const name = typeof item.name === "string" ? item.name : "";
        const kind = item.kind === "page" || item.kind === "search" ? item.kind : "missing";
        const url = typeof item.url === "string" && item.url.startsWith(CIVITAI_PREFIX) ? item.url : "";
        let el;
        if (kind !== "missing" && url) {
            el = document.createElement("a");
            el.href = url;
            el.target = "_blank";
            el.rel = "noopener noreferrer";
        } else {
            el = document.createElement("button");
            el.type = "button";
            el.disabled = true;
        }
        el.className = "pb-lora-link pb-lora-" + (url ? kind : "missing");
        el.dataset.name = name;
        el.title = typeof item.title === "string" && item.title ? item.title : name;
        const mark = document.createElement("span");
        mark.className = "pb-lora-mark";
        mark.setAttribute("aria-hidden", "true");
        mark.textContent = LORA_KIND_MARK[url ? kind : "missing"];
        const label = document.createElement("span");
        label.className = "pb-lora-name";
        label.textContent = loraLabel(name);
        el.append(mark, label);
        return el;
    }

    function setupLoraLinks() {
        const box = gradioApp().querySelector("#pb_lora_links");
        const left = gradioApp().querySelector("#pb_left");
        if (!box || !left) {
            console.warn("[PromptBlocks] LoRA link row / form not found; no Civitai buttons");
            return;
        }
        let lastKey = null;
        let seq = 0;
        let typingTimer = null;

        const render = items => {
            box.replaceChildren(...items.filter(x => x && typeof x === "object").map(loraLinkElement));
        };

        const refresh = async force => {
            const names = formLoraNames();
            const key = JSON.stringify(names);
            if (!force && key === lastKey) return;
            lastKey = key;
            const mine = ++seq;
            if (!names.length) {
                render([]);
                return;
            }
            let items;
            try {
                const res = await fetch("/promptblocks/lora_links", {
                    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ names }),
                });
                if (!res.ok) throw new Error("HTTP " + res.status);
                items = await res.json();
            } catch (err) {
                console.error("[PromptBlocks] could not load the LoRA links:", err);
                if (mine === seq) lastKey = null;  // try again on the next trigger
                return;
            }
            if (mine !== seq) return;  // an older answer arriving after a newer request
            render(Array.isArray(items) ? items : []);
        };

        const typed = () => {
            clearTimeout(typingTimer);
            typingTimer = setTimeout(() => {
                typingTimer = null;
                refresh(false);
            }, LORA_LINKS_DEBOUNCE_MS);
        };
        left.addEventListener("input", typed, true);
        left.addEventListener("change", typed, true);

        // Server-set values: the form signal (a block (re)loaded -> ask again even for the same names, a LoRA
        // file may have got its Civitai info) and status changes; the values are rendered together with them,
        // the short delay lets Gradio finish that render.
        const signal = gradioApp().querySelector("#pb_form_epoch");
        let signalTimer = null;
        const onSignal = force => () => {
            // While the user types, the debounce decides (a status change must not cut it short).
            if (!force && typingTimer !== null) return;
            clearTimeout(signalTimer);
            signalTimer = setTimeout(() => refresh(force), 120);
        };
        if (signal) new MutationObserver(onSignal(true)).observe(signal, {
            childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["data-pb-form"],
        });
        const status = gradioApp().querySelector("#pb_status");
        if (status) new MutationObserver(onSignal(false)).observe(status, {
            childList: true, subtree: true, characterData: true,
        });
        // Safety net for other programmatic changes: only while nobody is typing.
        setInterval(() => {
            if (typingTimer === null && left.offsetParent !== null) refresh(false);
        }, 1000);
        refresh(true);
    }

    // ---------- Management tab: "⚠ Creates N Forge Couple region lines" (design notes 54.10 item 2 / 57) ----------
    // The line count is the server's (POST /promptblocks/couple_lines -> pb_core.couple_hint, the engine's own
    // break rule; never re-implemented here). Sent: the raw "Couple Separator" value of the txt2img Forge
    // Couple widget (#forge_couple_t2i .fc_separator, the same element the accordion preview reads), the form's
    // CURRENT Text and sub-block rows; the server answers with no warnings while the "Forge Couple integration" setting is off (read per request). No Couple widget
    // on the page (Couple not installed) -> no request, no warning. Couple's own Enable checkbox is not looked at
    // (the user may switch it on later). Triggers like the Civitai buttons: typing (debounced), the form signal
    // (block (re)loaded: always asked again, the integration setting may have changed), status changes and a slow
    // poll that also notices a changed separator; a request is only sent when what it would send changed.
    // Lines are text only (textContent), never HTML.
    const COUPLE_LINES_DEBOUNCE_MS = 400;

    function coupleSeparator() {
        const root = gradioApp().querySelector("#forge_couple_t2i");
        if (!root) return null;
        const sep = root.querySelector(".fc_separator input, .fc_separator textarea");
        return sep && typeof sep.value === "string" ? sep.value : null;
    }

    function formCoupleTexts() {
        const app = gradioApp();
        const subs = [];
        for (let i = 0; ; i++) {
            const text = app.querySelector(`#pb_sub_text_${i}`);
            if (!text) break;
            subs.push({ name: fieldValue(app.querySelector(`#pb_sub_name_${i}`)), text: fieldValue(text) });
        }
        return { text: fieldValue(app.querySelector("#pb_text")), subs };
    }

    function renderLines(box, lines) {
        if (!box) return;
        const items = (Array.isArray(lines) ? lines : [lines]).filter(x => typeof x === "string" && x);
        box.replaceChildren(...items.map(line => {
            const p = document.createElement("p");
            p.textContent = line;
            return p;
        }));
    }

    function setupCoupleLines() {
        const main = gradioApp().querySelector("#pb_couple_lines");
        const subBox = gradioApp().querySelector("#pb_sub_couple_lines");
        const left = gradioApp().querySelector("#pb_left");
        if (!main || !left) {
            console.warn("[PromptBlocks] Couple line warning box / form not found; no region line warning");
            return;
        }
        let lastKey = null;
        let seq = 0;
        let typingTimer = null;

        const render = data => {
            renderLines(main, data && data.text);
            renderLines(subBox, data && data.subs);
        };

        const refresh = async force => {
            const separator = coupleSeparator();
            const form = formCoupleTexts();
            const key = JSON.stringify([separator, form]);
            if (!force && key === lastKey) return;
            lastKey = key;
            const mine = ++seq;
            if (separator === null) {  // Forge Couple not on the page
                render(null);
                return;
            }
            let data;
            try {
                const res = await fetch("/promptblocks/couple_lines", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ separator, text: form.text, subs: form.subs }),
                });
                if (!res.ok) throw new Error("HTTP " + res.status);
                data = await res.json();
            } catch (err) {
                console.error("[PromptBlocks] could not check the Couple region lines:", err);
                if (mine === seq) lastKey = null;  // try again on the next trigger
                return;
            }
            if (mine !== seq) return;  // an older answer arriving after a newer request
            render(data && typeof data === "object" ? data : null);
        };

        const typed = () => {
            clearTimeout(typingTimer);
            typingTimer = setTimeout(() => {
                typingTimer = null;
                refresh(false);
            }, COUPLE_LINES_DEBOUNCE_MS);
        };
        left.addEventListener("input", typed, true);
        left.addEventListener("change", typed, true);

        const signal = gradioApp().querySelector("#pb_form_epoch");
        let signalTimer = null;
        const onSignal = force => () => {
            if (!force && typingTimer !== null) return;
            clearTimeout(signalTimer);
            signalTimer = setTimeout(() => refresh(force), 120);
        };
        if (signal) new MutationObserver(onSignal(true)).observe(signal, {
            childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["data-pb-form"],
        });
        const status = gradioApp().querySelector("#pb_status");
        if (status) new MutationObserver(onSignal(false)).observe(status, {
            childList: true, subtree: true, characterData: true,
        });
        // Safety net (other programmatic changes, a separator changed in txt2img): only while nobody is typing
        // and the form is shown.
        setInterval(() => {
            if (typingTimer === null && left.offsetParent !== null) refresh(false);
        }, 1000);
        refresh(true);
    }

    // ---------- Management tab: "Forge Couple" panel visibility + dimming (design notes section 56 step 3) ----------
    // Cosmetic only, no Gradio events: the panel's fields are always in the form (loaded with the block's stored
    // setting, saved with it), hiding only sets CSS classes. #pb_couple_acc gets pb-couple-shown (style.css hides
    // the accordion without it) when the same rule as pb_core.couple_switch.panel_shown holds: the form's CURRENT
    // Category is one of /promptblocks/blocks "couple_categories" (the Settings list, read per request), OR the
    // loaded block (data-pb-loaded of the Editing line) has a stored "couple" setting in the block data, OR the
    // Mode radio is not Leave. pb-couple-not-on dims the On-only fields while Mode is not On. Re-evaluated on
    // typing / clicks in the form or the panel, form signals, Editing line changes, new block data, and a slow poll.
    const COUPLE_MODE_LEAVE = "Leave";
    const COUPLE_MODE_ON = "On";

    function coupleMode() {
        const checked = gradioApp().querySelector('#pb_couple_mode input[type="radio"]:checked');
        return checked ? checked.value : COUPLE_MODE_LEAVE;
    }

    function couplePanelShown(category, mode, loaded) {
        const core = PB.core;
        const data = core && core.pb.data ? core.pb.data : null;
        const cats = data && Array.isArray(data.couple_categories) ? data.couple_categories : [];
        const cat = (category || "").trim();
        if (cat && cats.includes(cat)) return true;
        const b = loaded && data && data.blocks ? data.blocks[loaded] : null;
        if (b && typeof b === "object" && b.couple && typeof b.couple === "object") return true;
        return mode !== COUPLE_MODE_LEAVE;
    }

    function syncCouplePanel() {
        const acc = gradioApp().querySelector("#pb_couple_acc");
        if (!acc) return;
        const editing = gradioApp().querySelector("#pb_editing");
        const mode = coupleMode();
        const shown = couplePanelShown(fieldValue(gradioApp().querySelector("#pb_category")), mode,
                                       editing ? loadedName(editing) : "");
        if (acc.classList.contains("pb-couple-shown") !== shown) acc.classList.toggle("pb-couple-shown", shown);
        const notOn = mode !== COUPLE_MODE_ON;
        if (acc.classList.contains("pb-couple-not-on") !== notOn) acc.classList.toggle("pb-couple-not-on", notOn);
    }

    function setupCouplePanel() {
        const left = gradioApp().querySelector("#pb_left");
        const acc = gradioApp().querySelector("#pb_couple_acc");
        if (!left || !acc) {
            console.warn("[PromptBlocks] form / Forge Couple panel not found; the panel stays hidden");
            return;
        }
        let timer = null;
        const schedule = () => {
            clearTimeout(timer);
            timer = setTimeout(syncCouplePanel, 60);
        };
        // #pb_left for the Category field, the panel itself (it sits in the block browser column) for its Mode radio.
        for (const root of [left, acc]) {
            for (const type of ["input", "change", "focusout", "click"]) root.addEventListener(type, schedule, true);
            root.addEventListener("mousedown", e => {
                if (e.target instanceof Element && e.target.closest("ul.options li")) schedule();
            }, true);
        }
        for (const id of ["pb_form_epoch", "pb_status", "pb_editing"]) {
            const el = gradioApp().querySelector(`#${id}`);
            if (el) new MutationObserver(schedule).observe(el, {
                childList: true, subtree: true, characterData: true, attributes: true,
            });
        }
        if (PB.core && typeof PB.core.onData === "function") PB.core.onData(schedule);
        // Safety net for programmatic changes (a loaded Category / Mode sets values without DOM events). Gated on
        // the form column (#pb_left) being rendered, i.e. the tab is shown: the hidden panel's own offsetParent is
        // null by design, so it cannot serve as the gate.
        setInterval(() => {
            if (left.offsetParent !== null) syncCouplePanel();
        }, 500);
        syncCouplePanel();
    }

    // ---------- Management tab: "Draft from LoRA" banner (design notes section 47) ----------
    // "Put into form" writes a new .pb-draft-banner element (a new data-pb-draft serial each time) into
    // #pb_draft_banner together with a "dirty" form signal. The banner must stay until the form is saved or
    // replaced (another block, New, Reload, Delete, Restore): exactly the "clean N" signals, so the first one
    // after it hides the element (class pb-draft-done; style.css hides the box while no banner is shown). A
    // refused switch or a failed Save sends no signal, so the banner stays with the kept form.

    function setupDraftBanner() {
        const box = gradioApp().querySelector("#pb_draft_banner");
        const signal = gradioApp().querySelector("#pb_form_epoch");
        if (!box || !signal) {
            console.warn("[PromptBlocks] draft banner / form signal not found; the draft banner is not hidden");
            return;
        }
        watchFormSignal(signal, text => {
            if (text.split(/\s+/)[0] !== "clean") return;
            for (const el of box.querySelectorAll(".pb-draft-banner")) el.classList.add("pb-draft-done");
        });
    }

    // ---------- Management tab: LoRA draft inbox (design notes section 47 step 3) ----------
    // 1. Count notice: the PromptBlocks tab button gets " (n)" (a span of its own, class pb-inbox-count) while n
    //    drafts are waiting (GET /promptblocks/lora_inbox -> {count, baseline_needed}; cheap, no scan). Asked on
    //    page load, when the tab is opened and whenever the inbox's note line changes (every scan / dismiss /
    //    restore / save refreshes it). At 0 the span is removed: the plain label is back. Gradio replaces the
    //    tab button when the selected tab changes, so the span is put back on tab-nav changes (and a slow poll).
    // 2. Tab open = a scan: when #tab_promptblocks_tab becomes visible, the ↻ next to the LoRA dropdown is pressed
    //    (its handler scans the LoRA folder). No other trigger, no polling of the folder.
    // 3. Tile tooltips: path + kind of each inbox tile, from the note's data-pb-inbox-tips (title text only).
    const INBOX_TAB_ID = "tab_promptblocks_tab";
    const INBOX_TAB_LABEL = "PromptBlocks";
    const INBOX_GALLERIES = { drafts: "pb_lora_inbox_gallery", noinfo: "pb_lora_noinfo_gallery",
                              dismissed: "pb_lora_dismissed_gallery" };
    const inbox = { count: 0, seq: 0 };

    function ownLabel(btn) {
        // The button's text without our count span.
        let text = "";
        for (const node of btn.childNodes) {
            if (!(node instanceof Element && node.classList.contains("pb-inbox-count"))) text += node.textContent || "";
        }
        return text.trim();
    }

    function inboxTabButton() {
        const app = gradioApp();
        const byId = app.querySelector(`#${INBOX_TAB_ID}-button`) ||
            app.querySelector(`button[aria-controls="${INBOX_TAB_ID}"]`);
        if (byId) return byId;
        for (const b of app.querySelectorAll(".tab-nav button, [role='tab']")) {
            if (ownLabel(b) === INBOX_TAB_LABEL) return b;
        }
        return null;
    }

    function applyInboxCount() {
        const btn = inboxTabButton();
        if (!btn) return;
        let span = btn.querySelector(".pb-inbox-count");
        if (inbox.count > 0) {
            if (!span) {
                span = document.createElement("span");
                span.className = "pb-inbox-count";
                btn.appendChild(span);
            }
            const text = ` (${inbox.count})`;
            if (span.textContent !== text) span.textContent = text;
            const tip = inbox.count === 1 ? "1 new LoRA draft waiting (Create from LoRA)"
                : `${inbox.count} new LoRA drafts waiting (Create from LoRA)`;
            if (btn.title !== tip) btn.title = tip;
            btn.dataset.pbInboxTip = "1";
        } else {
            if (span) span.remove();
            if (btn.dataset.pbInboxTip) {
                btn.removeAttribute("title");
                delete btn.dataset.pbInboxTip;
            }
        }
    }

    async function refreshInboxCount() {
        const mine = ++inbox.seq;
        let data;
        try {
            const res = await fetch("/promptblocks/lora_inbox");
            if (!res.ok) throw new Error("HTTP " + res.status);
            data = await res.json();
        } catch (err) {
            console.error("[PromptBlocks] could not load the LoRA draft count:", err);
            return;
        }
        if (mine !== inbox.seq) return;  // an older answer arriving after a newer request
        const n = data && Number.isInteger(data.count) && data.count > 0 ? data.count : 0;
        inbox.count = n;
        applyInboxCount();
    }

    function applyInboxTips() {
        const note = gradioApp().querySelector("#pb_lora_inbox_note [data-pb-inbox-tips]");
        let tips = {};
        try {
            tips = note ? JSON.parse(note.getAttribute("data-pb-inbox-tips") || "{}") : {};
        } catch (err) {
            tips = {};
        }
        for (const [group, id] of Object.entries(INBOX_GALLERIES)) {
            const list = Array.isArray(tips[group]) ? tips[group] : [];
            const buttons = gradioApp().querySelectorAll(`#${id} button.thumbnail-item`);
            buttons.forEach((btn, i) => {
                const tip = typeof list[i] === "string" ? list[i] : "";
                if (btn.title !== tip) btn.title = tip;
            });
        }
    }

    function setupLoraInbox() {
        const tab = pbTab();
        const scanBtn = () => gradioApp().querySelector("#pb_lora_refresh_btn");
        if (!tab) {
            console.warn("[PromptBlocks] management tab not found; no LoRA draft count");
            return;
        }
        // Tab open -> scan (the ↻ of the LoRA dropdown) and ask for the count.
        let wasVisible = tabVisible();
        new MutationObserver(() => {
            const now = tabVisible();
            if (now && !wasVisible) {
                const btn = scanBtn();
                if (btn) btn.click();
                refreshInboxCount();
            }
            wasVisible = now;
        }).observe(tab, { attributes: true, attributeFilter: ["style", "class", "hidden"] });

        // The note line changes after every inbox refresh: count + tooltips.
        const box = gradioApp().querySelector("#pb_lora_inbox_note");
        let noteTimer = null;
        if (box) {
            new MutationObserver(() => {
                clearTimeout(noteTimer);
                noteTimer = setTimeout(() => {
                    applyInboxTips();
                    refreshInboxCount();
                }, 120);
            }).observe(box, { childList: true, subtree: true, characterData: true, attributes: true });
        } else console.warn("[PromptBlocks] LoRA inbox note not found; the count follows only page load / tab open");
        for (const id of Object.values(INBOX_GALLERIES)) {
            const g = gradioApp().querySelector(`#${id}`);
            if (g) new MutationObserver(() => applyInboxTips()).observe(g, {
                childList: true, subtree: true, attributes: true, attributeFilter: ["src", "alt"],
            });
        }
        // Gradio replaces the tab button when another tab is selected: put the count back.
        const btn = inboxTabButton();
        const nav = btn ? btn.parentElement : null;
        if (nav) new MutationObserver(() => applyInboxCount()).observe(nav, { childList: true, subtree: true });
        else console.warn("[PromptBlocks] PromptBlocks tab button not found; the count is not shown yet");
        setInterval(() => {
            applyInboxCount();
            if (tabVisible()) applyInboxTips();
        }, 1500);
        applyInboxTips();
        refreshInboxCount();
    }

    function setupManagementTab() {
        const tips = {
            pb_save_btn: "Save (Ctrl+S or Ctrl+Enter inside this tab)",
            pb_save_fab: "Save (Ctrl+S or Ctrl+Enter inside this tab)",
            pb_reload_btn: "Reload: discard the changes in the form and show the saved version again (a new block: blank form)",
            pb_refresh_btn: "Refresh: reload the block list (e.g. after editing blocks.json by hand)",
            pb_duplicate_btn: "Copy this form under a new name; Save creates the copy",
            pb_lora_refresh_btn: "Refresh the LoRA list (new files, used marks)",
            pb_lora_put_btn: "Fill the form with a new block drafted from this LoRA (a changed form is saved first, like New)",
            pb_lora_open_next_btn: "Put the newest waiting draft into the form (like Put into form)",
            pb_lora_dismiss_btn: "Remove the selected draft from the inbox (Show dismissed → Restore brings it back)",
            pb_lora_dismiss_all_btn: "Remove every draft shown above from the inbox (Restore brings one back)",
            pb_lora_restore_btn: "Put the selected dismissed draft back into the inbox",
        };
        for (const [id, tip] of Object.entries(tips)) {
            const el = gradioApp().querySelector(`#${id}`);
            if (el) el.title = tip;
        }
        setupToast();
        setupDirtyMarker();
        setupSubRowClasses();
        setupLoadedHighlight();
        setupLoraLinks();
        setupCoupleLines();
        setupCouplePanel();
        setupDraftBanner();
        setupLoraInbox();
    }

    PB.tab = { onSaveShortcut, setupManagementTab };
})();
