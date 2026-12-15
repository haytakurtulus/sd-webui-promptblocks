// PromptBlocks accordion extras (txt2img / img2img): preview panel, message lines, "Pin last picks",
// "Save selection as block" (design notes section 29: needs promptblocks_00_core.js, loaded before this
// file by Forge's filename order).
(() => {
    const PB = window.PromptBlocks;
    if (!PB || !PB.core) {
        console.error("[PromptBlocks] promptblocks_20_accordion.js not initialised: missing PromptBlocks.core (promptblocks_00_core.js must load first)");
        return;
    }
    const { pb, refetchDataFresh } = PB.core;

    // ---------- Preview panel ----------

    const previewTimers = {};

    function readSeed(tab) {
        const input = gradioApp().querySelector(`#pb_block_seed_${tab} input`);
        if (!input) return null;
        const v = parseInt(input.value, 10);
        return Number.isNaN(v) || v < 0 ? null : v;
    }

    // Section 33 E: with a fixed Block seed the button does not show what Generate will make, so its
    // label says so; with -1 it is the plain "Another example". Called on every seed field input /
    // change and on every preview render.
    const REROLL_LABEL = "Another example";
    const REROLL_LABEL_FIXED = "Random example (not this seed)";

    function updateRerollLabel(tab) {
        const btn = gradioApp().querySelector(`#pb_reroll_${tab}`);
        if (!btn) return;
        const label = readSeed(tab) === null ? REROLL_LABEL : REROLL_LABEL_FIXED;
        if (btn.textContent !== label) btn.textContent = label;
    }

    // ---------- Block seed field: dice button and "seed fixed" header mark (design notes section 42) ----------

    const SEED_MARK_TEXT = " · seed fixed";
    const lastSeeds = {};

    // A <span> of our own inside the header's label span: Gradio only ever rewrites its own text node
    // there, and clicks bubble to the header button as before.
    function updateSeedMark(tab) {
        const label = gradioApp().querySelector(`#pb_accordion_${tab} .label-wrap > span`);
        if (!label) return;
        const mark = label.querySelector(".pb-seed-mark");
        const fixed = readSeed(tab) !== null;
        if (!fixed) {
            if (mark) mark.remove();
        } else if (!mark) {
            const el = document.createElement("span");
            el.className = "pb-seed-mark";
            el.textContent = SEED_MARK_TEXT;
            label.append(el);
        }
    }

    // The field's value may have changed, by the user or by Gradio. Cheap and idempotent.
    function onSeedValue(tab) {
        try {
            updateSeedMark(tab);
            updateRerollLabel(tab);
            const seed = readSeed(tab);
            if (lastSeeds[tab] === seed) return;
            lastSeeds[tab] = seed;
            schedulePreview(tab);
        } catch (err) {
            console.error("[PromptBlocks] block seed update failed:", err);
        }
    }

    // A paste makes Gradio assign input.value, which fires no DOM event and (show_progress=False) need not
    // add or remove any element, so neither "input" nor onAfterUiUpdate sees it reliably. The assignment
    // itself is watched: an own `value` property that forwards to the native one.
    function watchSeedField(tab, input) {
        lastSeeds[tab] = readSeed(tab);
        for (const ev of ["input", "change"]) input.addEventListener(ev, () => onSeedValue(tab));
        const native = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
        Object.defineProperty(input, "value", {
            configurable: true,
            enumerable: true,
            get() { return native.get.call(this); },
            set(v) {
                native.set.call(this, v);
                onSeedValue(tab);
            },
        });
        onSeedValue(tab);
    }

    function setupDice(tab, input) {
        const btn = gradioApp().querySelector(`#pb_seed_dice_${tab}`);
        if (!btn) {
            console.warn("[PromptBlocks] dice button not found:", tab);
            return;
        }
        btn.addEventListener("click", () => {
            input.value = "-1";
            // Gradio's Number (Svelte bind:value) reads the field on "input"; the value then goes to Python
            // with the next Generate. The "input" listener in boot also refreshes the preview.
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.dispatchEvent(new Event("change", { bubbles: true }));
        });
    }

    async function updatePreview(tab, forceRandom) {
        const box = gradioApp().querySelector(`#pb_preview_${tab}`);
        const ta = gradioApp().querySelector(`#${tab}_prompt textarea`);
        updateRerollLabel(tab);
        if (!box || !ta) return;

        const body = { prompt: ta.value, seed: forceRandom ? null : readSeed(tab) };
        // Section 53: Forge Couple's (and ADetailer's) current values of this tab, and (section 54 P6) the
        // accordion's two ADetailer checkboxes; nothing extra when none of them is on the page.
        const extra = integrationValues(tab);
        lastIntegration[tab] = JSON.stringify(extra);
        if (extra) Object.assign(body, extra);
        let res;
        try {
            const r = await fetch("/promptblocks/preview", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            res = await r.json();
        } catch (err) {
            box.textContent = "Preview failed: " + err;
            return;
        }

        box.innerHTML = "";
        if (res.error) {
            const e = document.createElement("div");
            e.className = "pb-warn";
            e.textContent = "⚠ " + res.error;
            box.append(e);
            return;
        }
        const label = document.createElement("div");
        label.className = "pb-preview-label";
        label.textContent = res.from_field
            ? `Exact first image (seed ${res.seed}, from Block seed field):`
            : `Random example (seed ${res.seed}):`;
        box.append(label);
        // Section 56: what the per-block Forge Couple switch decided (only when it changes Couple).
        if (res.couple_switch) {
            const switchLine = document.createElement("div");
            switchLine.className = "pb-preview-subs pb-preview-couple-switch";
            switchLine.textContent = res.couple_switch;
            box.append(switchLine);
        }
        if (Array.isArray(res.regions) && res.regions.length) {
            // Section 53: one line per Forge Couple region instead of the single text.
            for (const r of res.regions) {
                const line = document.createElement("div");
                line.className = "pb-preview-text pb-preview-region";
                const name = document.createElement("span");
                name.className = "pb-preview-region-label";
                name.textContent = r.label + ": ";
                const value = document.createElement("span");
                value.textContent = r.text || "(empty line)";
                line.append(name, value);
                box.append(line);
            }
        } else {
            const text = document.createElement("div");
            text.className = "pb-preview-text";
            text.textContent = res.text || "(empty prompt)";
            box.append(text);
        }
        // Section 33 E: while the Block seed field is >= 0, say which seed Generate will use.
        const fieldSeed = readSeed(tab);
        if (fieldSeed !== null) {
            const seedLine = document.createElement("div");
            seedLine.className = "pb-preview-subs pb-preview-seed";
            seedLine.textContent = `Generate will use seed ${fieldSeed}`;
            box.append(seedLine);
        }
        const picked = [];
        const sep = pb.data ? pb.data.sub_separator || "." : ".";
        for (const p of res.subs_picked || []) {
            const s = p.parent + sep + p.sub;
            if (!picked.includes(s)) picked.push(s);
        }
        if (picked.length) {
            const subsLine = document.createElement("div");
            subsLine.className = "pb-preview-subs";
            subsLine.textContent = "Sub-blocks: " + picked.join(", ");
            box.append(subsLine);
        }
        // With Forge Couple regions the slots are per region ("region_slots"), e.g.
        // "Occupied slots: Region 1: Outfit; Background: Hat"; otherwise the prompt-wide list.
        let slotsText = "";
        if (Array.isArray(res.region_slots)) {
            slotsText = res.region_slots.filter(r => (r.slots || []).length)
                .map(r => `${r.label}: ${r.slots.join(", ")}`).join("; ");
        } else {
            slotsText = (res.occupied_slots || []).join(", ");
        }
        if (slotsText) {
            const slotsLine = document.createElement("div");
            slotsLine.className = "pb-preview-subs pb-preview-slots";
            slotsLine.textContent = "Occupied slots: " + slotsText;
            box.append(slotsLine);
        }
        // Section 43: the outcome of each %Category?NN token of this example.
        for (const line of res.chance || []) {
            const chanceLine = document.createElement("div");
            chanceLine.className = "pb-preview-subs pb-preview-chance";
            chanceLine.textContent = line;
            box.append(chanceLine);
        }
        // Section 31a: what the used blocks add to each ADetailer tab (only tabs with additions).
        const ad = res.adetailer || {};
        for (const t of ad.tabs || []) {
            const adLine = document.createElement("div");
            adLine.className = "pb-preview-subs pb-preview-ad";
            adLine.textContent = `ADetailer ${t.label}: + ` + (t.items || []).map((i) => i.text).join(", ");
            adLine.title = (t.items || []).map((i) => `${i.block}: ${i.text}`).join("\n");
            box.append(adLine);
        }
        // Section 53: what ADetailer's 1st tab gets per face (Forge Couple Basic Horizontal).
        for (const part of res.ad_parts || []) {
            const faceLine = document.createElement("div");
            faceLine.className = "pb-preview-subs pb-preview-ad pb-preview-face";
            faceLine.textContent = `${part.label}: ${part.text}`;
            box.append(faceLine);
        }
        for (const e of ad.errors || []) {
            const w = document.createElement("div");
            w.className = "pb-warn";
            w.textContent = "⚠ " + e;
            box.append(w);
        }
        // Section 53: Forge Couple notes (integration off, separator typo, Vertical, sort order, ...).
        for (const note of res.notes || []) {
            const w = document.createElement("div");
            w.className = "pb-warn pb-preview-note";
            w.textContent = "⚠ " + note;
            box.append(w);
        }
        // Section 38: what a ban changed in this example (only lines when something changed).
        for (const line of res.bans || []) {
            const w = document.createElement("div");
            w.className = "pb-warn pb-preview-ban";
            w.textContent = line;
            box.append(w);
        }
        if (res.unknown.length) {
            const w = document.createElement("div");
            w.className = "pb-warn";
            w.textContent = "⚠ Unknown: " + res.unknown.join(", ");
            box.append(w);
        }
        for (const c of res.all_inactive || []) {
            const w = document.createElement("div");
            w.className = "pb-warn";
            w.textContent = `⚠ ${pb.data ? pb.data.category_symbol : "%"}${c}: all blocks inactive`;
            box.append(w);
        }
    }

    function schedulePreview(tab) {
        clearTimeout(previewTimers[tab]);
        previewTimers[tab] = setTimeout(() => updatePreview(tab, false), 400);
    }

    // ---------- Forge Couple / ADetailer widgets of the same tab (design notes section 53) ----------
    // Read-only DOM reads of other extensions' Gradio widgets; any missing piece -> null (nothing sent).
    // Forge Couple (lib_couple/ui.py, couple_ui): gr.Accordion elem_id "forge_couple_t2i" / "_i2i"; the
    // "Enable" / "Compatibility" checkboxes in the ".fc-checkbox" column; the "Region Assignment" radio
    // (Basic / Advanced / Mask); the "Couple Separator" textbox (elem_classes "fc_separator", a single-line
    // <input>, as Couple's own couple.js reads it); "Tile Direction" (Horizontal / Vertical) in the
    // ".fc_bsc" group; "Global Effect" (None / First Line / Last Line, elem_classes "fc_global_effect");
    // img2img only: "Enable Tile Mode" (lib_couple/ui_tile.py). Common Prompts: the "Syntax" radio
    // (off / { } / < >, lib_couple/ui.py lines 178-180) in the accordion elem_id "forge_couple_cmp_t2i" /
    // "_i2i" (lines 172-175); sent as "common_parser" only when readable (the server's default is "off").
    // ADetailer (aaaaaa/ui.py, elem_id(): "script_<tab>_adetailer_<item>", no suffix for the 1st tab): the
    // global Enable is Forge's InputAccordion "ad_main_accordion" (hidden Gradio checkbox
    // "<id>-checkbox", kept in sync by Forge's inputAccordion.js), "ad_tab_enable", "ad_model" (dropdown,
    // its <input> shows the value), "ad_prompt" (textarea).

    const coupleWarned = {};

    function checkboxByLabel(scope, text) {
        for (const label of scope.querySelectorAll("label")) {
            const input = label.querySelector("input[type=checkbox]");
            if (input && label.textContent.trim() === text) return input;
        }
        return null;
    }

    // The checked value among the radio inputs with exactly these values inside `scope`; null when one of
    // them is missing or none is checked.
    function checkedRadio(scope, values) {
        const inputs = values.map(v => scope.querySelector(`input[type=radio][value="${v}"]`));
        if (inputs.some(i => !i)) return null;
        const on = inputs.find(i => i.checked);
        return on ? on.value : null;
    }

    function readCouple(tab) {
        try {
            const root = gradioApp().querySelector(`#forge_couple_${tab === "img2img" ? "i2i" : "t2i"}`);
            if (!root) return null;  // Forge Couple not installed / not in this tab
            const box = root.querySelector(".fc-checkbox");
            const enable = box ? checkboxByLabel(box, "Enable") : null;
            const compat = box ? checkboxByLabel(box, "Compatibility") : null;
            const sep = root.querySelector(".fc_separator input, .fc_separator textarea");
            const mode = checkedRadio(root, ["Basic", "Advanced", "Mask"]);
            const direction = checkedRadio(root.querySelector(".fc_bsc") || root, ["Horizontal", "Vertical"]);
            const background = checkedRadio(root.querySelector(".fc_global_effect") || root,
                                            ["None", "First Line", "Last Line"]);
            if (!enable || !sep || !mode || !direction || !background) {
                if (!coupleWarned[tab]) {
                    coupleWarned[tab] = true;
                    console.warn("[PromptBlocks] Forge Couple widgets not readable in " + tab +
                        "; the preview ignores Forge Couple there");
                }
                return null;
            }
            const tile = checkboxByLabel(root, "Enable Tile Mode");
            const result = { enable: enable.checked, compatibility: compat ? compat.checked : true, mode,
                             separator: sep.value, direction, background, use_tile: tile ? tile.checked : false };
            // Section 56: "Global Effect Weight" slider (Gradio's number box in the ".fc_bsc" group); sent only
            // when readable (the server's default is Couple's 0.5).
            const weightBox = (root.querySelector(".fc_bsc") || root).querySelector("input[type=number]");
            const weight = weightBox ? parseFloat(weightBox.value) : NaN;
            if (Number.isFinite(weight)) result.background_weight = weight;
            const cmp = gradioApp().querySelector(`#forge_couple_cmp_${tab === "img2img" ? "i2i" : "t2i"}`);
            const syntax = cmp ? checkedRadio(cmp, ["off", "{ }", "< >"]) : null;
            if (syntax) result.common_parser = syntax;
            return result;
        } catch (err) {
            return null;
        }
    }

    function readAdetailer(tab) {
        try {
            const app = gradioApp();
            const id = item => `#script_${tab}_adetailer_${item}`;
            const enable = app.querySelector(`${id("ad_main_accordion")}-checkbox input[type=checkbox]`) ||
                app.querySelector(`${id("ad_main_accordion")}-visible-checkbox`);
            const tabEnable = app.querySelector(`${id("ad_tab_enable")} input[type=checkbox]`);
            const model = app.querySelector(`${id("ad_model")} input`);
            const prompt = app.querySelector(`${id("ad_prompt")} textarea`);
            if (!enable || !tabEnable || !model || !prompt) return null;
            return { enable: enable.checked, tab_enable: tabEnable.checked, model: model.value,
                     prompt: prompt.value };
        } catch (err) {
            return null;
        }
    }

    function ownCheckbox(id) {
        const input = gradioApp().querySelector(`#${id} input[type=checkbox]`);
        return input ? input.checked : null;
    }

    // The extra request fields, or null when there is nothing to send. "couple" (and ADetailer's own
    // values in "adetailer") only with readable Couple widgets; the accordion's two ADetailer checkboxes
    // always when they exist (section 54 P6: "Add ADetailer text" off hides the ADetailer lines with or
    // without Couple, as Generate adds nothing then).
    function integrationValues(tab) {
        const c = readCouple(tab);
        const extra = {};
        if (c) {
            extra.couple = c;
            const ad = readAdetailer(tab);
            if (ad) extra.adetailer = ad;
        }
        const add = ownCheckbox(`pb_add_adetailer_${tab}`);
        if (add !== null) extra.add_adetailer = add;
        const keep = ownCheckbox(`pb_keep_loras_adetailer_${tab}`);
        if (keep !== null) extra.keep_loras = keep;
        return Object.keys(extra).length ? extra : null;
    }

    // A Couple / ADetailer / checkbox change refreshes that tab's preview. Their values are compared with
    // the ones the last preview request sent, on any input / change event of the page and after Gradio UI
    // updates (a dropdown pick or a radio set by Gradio fires no DOM event): cheap reads, and nothing is
    // scheduled while they stay the same.
    const lastIntegration = {};

    function checkIntegration() {
        for (const tab of ["txt2img", "img2img"]) {
            try {
                const key = JSON.stringify(integrationValues(tab));
                if (!(tab in lastIntegration) || key === lastIntegration[tab]) continue;
                lastIntegration[tab] = key;
                schedulePreview(tab);
            } catch (err) {
                console.error("[PromptBlocks] Forge Couple check failed:", err);
            }
        }
    }

    // Read a moment AFTER the event: Gradio 4's radio inputs each have their own name (no native group), so
    // right after a click the old and the new choice are both checked until Svelte updates the group.
    function checkIntegrationSoon() {
        setTimeout(checkIntegration, 50);
    }

    function watchIntegrations() {
        for (const ev of ["input", "change"]) document.addEventListener(ev, checkIntegrationSoon, true);
        if (typeof onAfterUiUpdate === "function") onAfterUiUpdate(checkIntegration);
    }

    // ---------- Accordion message lines (design notes section 24 fix 3) ----------
    // #pb_pin_msg_<tab> and #pb_create_msg_<tab> show transient messages: each one is cleared by a
    // timeout (restarted when the message is replaced), by any input event of the tab's prompt textarea
    // (our own Pin / Save selection replace the prompt and dispatch "input" BEFORE they show their
    // message, so a success clears the other line and keeps its own), and the Pin line also by a new
    // Pin press and by the start / end of a generation (watchGeneration).

    const MSG_MS = 6000;
    const MSG_WARN_MS = 10000;
    const msgTimers = {};

    function showMessage(id, text, warn) {
        // Never throws: a missing element only means there is nothing to show.
        try {
            clearTimeout(msgTimers[id]);
            delete msgTimers[id];
            const box = gradioApp().querySelector(`#${id}`);
            if (!box) return;
            box.textContent = text || "";
            box.classList.toggle("pb-create-msg-warn", !!(text && warn));
            if (!text) return;
            msgTimers[id] = setTimeout(() => {
                delete msgTimers[id];
                const el = gradioApp().querySelector(`#${id}`);
                if (!el) return;
                el.textContent = "";
                el.classList.remove("pb-create-msg-warn");
            }, warn ? MSG_WARN_MS : MSG_MS);
        } catch (err) {
            console.error("[PromptBlocks] message line failed:", err);
        }
    }

    function clearMessages(tab) {
        showMessage(`pb_create_msg_${tab}`, "");
        showMessage(`pb_pin_msg_${tab}`, "");
    }

    // The Pin line talks about the picks of the last Generate; they change when a new one runs. Forge
    // shows #<tab>_interrupt while a generation runs and hides it again at the end (ui.js
    // showSubmitButtons / setSubmitButtonsVisibility set its style.display), so any change of that
    // display value clears the Pin line. Without the button only the other rules apply.
    function watchGeneration(tab) {
        try {
            const btn = gradioApp().querySelector(`#${tab}_interrupt`);
            if (!btn) return;
            let shown = btn.style.display;
            new MutationObserver(() => {
                if (btn.style.display === shown) return;
                shown = btn.style.display;
                showMessage(`pb_pin_msg_${tab}`, "");
            }).observe(btn, { attributes: true, attributeFilter: ["style"] });
        } catch (err) {
            console.error("[PromptBlocks] generation watch failed:", err);
        }
    }

    // ---------- "Pin last picks" (design notes section 15) ----------

    // Pin messages have their own line (#pb_pin_msg_<tab>, design notes 23b): the preview box is
    // rewritten by every preview refresh, which used to wipe the message right after the first press.
    function showPinMessage(tab, text, warn) {
        showMessage(`pb_pin_msg_${tab}`, text, warn);
    }

    function pinMessage(res) {
        // -> [text, warn]
        if (res.replaced > 0) {
            return [`Pinned ${res.replaced} pick${res.replaced === 1 ? "" : "s"} from the last Generate.`, false];
        }
        if (!res.available) {
            return res.generated
                ? ["The last Generate made no random picks - nothing to pin", true]
                : ["No picks recorded yet - generate first", true];
        }
        return ["Nothing to pin in this prompt", true];
    }

    async function pinLastPicks(tab) {
        const ta = gradioApp().querySelector(`#${tab}_prompt textarea`);
        if (!ta) return;
        showPinMessage(tab, "", false); // a repeated identical message still visibly re-appears
        let res;
        try {
            const r = await fetch("/promptblocks/pin", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ prompt: ta.value, tab }),
            });
            res = await r.json();
        } catch (err) {
            showPinMessage(tab, "⚠ Pin failed: " + err, true);
            return;
        }
        if (!res || typeof res !== "object") {
            showPinMessage(tab, "⚠ Pin failed", true);
            return;
        }
        if (res.error) { // section 49 A: blocks.json cannot be read
            showPinMessage(tab, "⚠ " + res.error, true);
            return;
        }
        if (res.replaced > 0 && typeof res.prompt === "string") {
            ta.value = res.prompt;
            pb.suppress = true; // no autocomplete popup for this programmatic change
            ta.dispatchEvent(new Event("input", { bubbles: true })); // also schedules the preview refresh
        }
        const [text, warn] = pinMessage(res);
        showPinMessage(tab, text, warn);
    }

    // ---------- Save prompt selection as a block (design notes section 16) ----------

    // The prompt textarea's CURRENT selection, read at click time (design notes 23b). A blurred textarea
    // keeps its selectionStart / selectionEnd, so focusing the Name / Category inputs does not lose it,
    // and a later click elsewhere in the prompt (caret only) correctly means "no selection".
    // Returns { start, end, text } without edge whitespace, or null (collapsed / whitespace only).
    function currentSelection(ta) {
        const start = ta.selectionStart;
        const end = ta.selectionEnd;
        if (typeof start !== "number" || typeof end !== "number" || start >= end) return null;
        // Leave edge whitespace in the prompt: "a, blue eyes ,b" with " blue eyes " -> "a, ~x ,b".
        const raw = ta.value.slice(start, end);
        const lead = raw.length - raw.trimStart().length;
        const text = raw.trim();
        if (!text) return null;
        return { start: start + lead, end: start + lead + text.length, text };
    }

    function showCreateMessage(tab, text, warn) {
        showMessage(`pb_create_msg_${tab}`, text, warn);
    }

    async function createFromSelection(tab) {
        const app = gradioApp();
        const ta = app.querySelector(`#${tab}_prompt textarea`);
        const nameInput = app.querySelector(`#pb_new_name_${tab}`);
        const catInput = app.querySelector(`#pb_new_cat_${tab}`);
        const btn = app.querySelector(`#pb_create_${tab}`);
        if (!ta || !nameInput || !catInput) return;
        if (btn && btn.disabled) return;  // a request is already running
        const sel = currentSelection(ta);
        if (!sel) {
            showCreateMessage(tab, "Select some text in the prompt first", true);
            return;
        }

        let res;
        if (btn) btn.disabled = true;
        try {
            const r = await fetch("/promptblocks/create", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name: nameInput.value, category: catInput.value, text: sel.text }),
            });
            res = await r.json();
        } catch (err) {
            showCreateMessage(tab, "⚠ Save failed: " + err, true);
            return;
        } finally {
            if (btn) btn.disabled = false;
        }
        if (!res || !res.ok) {
            showCreateMessage(tab, "⚠ " + ((res && res.error) || "Save failed"), true);
            return;
        }

        const token = res.token;
        // The prompt may have been edited while the request was running: only replace the exact range.
        if (ta.value.slice(sel.start, sel.end) === sel.text) {
            ta.value = ta.value.slice(0, sel.start) + token + ta.value.slice(sel.end);
            const caret = sel.start + token.length;
            ta.setSelectionRange(caret, caret);
            pb.suppress = true; // no autocomplete popup for this programmatic change
            ta.dispatchEvent(new Event("input", { bubbles: true }));
            showCreateMessage(tab, "Saved " + token, false);
        } else {
            showCreateMessage(tab, `Saved ${token} (the prompt changed meanwhile; insert ${token} yourself)`, true);
        }
        nameInput.value = "";
        // Popup + category list know the new block. "Fresh": a fetch already running may predate the save.
        await refetchDataFresh();
    }

    function setupCreate(tab) {
        const btn = gradioApp().querySelector(`#pb_create_${tab}`);
        if (!btn) {
            console.warn("[PromptBlocks] create row not found:", tab);
            return;
        }
        btn.addEventListener("click", () => createFromSelection(tab));
        for (const id of [`pb_new_name_${tab}`, `pb_new_cat_${tab}`]) {
            const input = gradioApp().querySelector(`#${id}`);
            if (!input) continue;
            input.addEventListener("keydown", e => {
                // Plain Enter = the button. Modified keys (e.g. Ctrl+Enter = Forge's Generate) pass through.
                if (e.key !== "Enter" || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.isComposing) return;
                e.preventDefault();
                e.stopPropagation();
                createFromSelection(tab);
            });
        }
    }

    PB.accordion = { updatePreview, schedulePreview, clearMessages, pinLastPicks, setupCreate, watchGeneration,
                     watchSeedField, setupDice, watchIntegrations, readCouple, readAdetailer };
})();
