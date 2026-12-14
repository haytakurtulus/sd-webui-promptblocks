// PromptBlocks bootstrap: registers the Save shortcut and the onUiLoaded setup, in the order the single
// promptblocks.js used (design notes section 29). Loaded last (Forge's filename order); does nothing
// but log one console error if a piece is missing.
(() => {
    const PB = window.PromptBlocks;
    const missing = ["core", "popup", "accordion", "tab", "weights"].filter(k => !PB || !PB[k]).map(k => "PromptBlocks." + k);
    if (typeof onUiLoaded !== "function") missing.push("onUiLoaded (WebUI script.js)");
    if (typeof gradioApp !== "function") missing.push("gradioApp (WebUI script.js)");
    if (missing.length) {
        console.error("[PromptBlocks] promptblocks_90_boot.js not initialised: missing " + missing.join(", ") +
            " (the promptblocks_*.js files must load in filename order)");
        return;
    }
    const { pb, loadData, refetchData } = PB.core;
    const { update, hide, onKeyDown, onPopupMouseMove, setPlainTokensOnly } = PB.popup;
    const { updatePreview, schedulePreview, clearMessages, pinLastPicks, setupCreate, watchGeneration,
            watchSeedField, setupDice, watchIntegrations } = PB.accordion;
    const { onSaveShortcut, setupManagementTab } = PB.tab;

    document.addEventListener("keydown", onSaveShortcut, true);

    onUiLoaded(async () => {
        try {
            setupManagementTab();
        } catch (err) {
            console.error("[PromptBlocks] management tab setup failed:", err);
        }
        try {
            PB.weights.setup();
        } catch (err) {
            console.error("[PromptBlocks] weight chart setup failed:", err);
        }

        if (!(await loadData())) return;

        pb.popup = document.createElement("div");
        pb.popup.className = "pb-popup";
        pb.popup.style.display = "none";
        pb.popup.addEventListener("mousemove", onPopupMouseMove);
        document.body.appendChild(pb.popup);

        // The popup's own listeners on one field (prompt boxes, the Bans box (section 39), the negative
        // prompt boxes and the tab's Text boxes (section 45)). Each field only once (WeakSet guard), so a
        // late attach (focusin below) can never double the listeners. Returns true when it attached now.
        const attached = new WeakSet();
        function attachPopup(el) {
            if (attached.has(el)) return false;
            attached.add(el);
            el.addEventListener("focus", refetchData);
            el.addEventListener("input", () => update(el));
            el.addEventListener("keydown", onKeyDown, true);
            el.addEventListener("blur", hide);
            return true;
        }

        for (const id of ["txt2img_prompt", "img2img_prompt"]) {
            const ta = gradioApp().querySelector(`#${id} textarea`);
            if (!ta) {
                console.warn("[PromptBlocks] textarea not found:", id);
                continue;
            }
            const tab = id.replace("_prompt", "");
            attachPopup(ta);
            ta.addEventListener("input", () => schedulePreview(tab));
            // Section 24 fix 3: a prompt edit makes both accordion messages obsolete.
            ta.addEventListener("input", () => clearMessages(tab));

            const reroll = gradioApp().querySelector(`#pb_reroll_${tab}`);
            if (reroll) reroll.addEventListener("click", () => updatePreview(tab, true));
            const pinBtn = gradioApp().querySelector(`#pb_pin_${tab}`);
            if (pinBtn) pinBtn.addEventListener("click", () => pinLastPicks(tab));
            setupCreate(tab);
            watchGeneration(tab);
            const seedInput = gradioApp().querySelector(`#pb_block_seed_${tab} input`);
            if (seedInput) {
                // Sections 33 E, 42: button label and header mark follow the field at once (the preview
                // waits 400 ms), also when Gradio changes it (paste).
                watchSeedField(tab, seedInput);
                setupDice(tab, seedInput);
                seedInput.addEventListener("input", () => schedulePreview(tab));
            } else console.warn("[PromptBlocks] Block seed field not found:", tab);
            updatePreview(tab, false);
        }
        // Section 53: Forge Couple / ADetailer changes refresh the preview.
        watchIntegrations();
        // Section 39: the management tab's Bans box (a single-line Gradio Textbox -> <input>). Bans take
        // only ~name / %Category, so no sub-block / slot lists there; no preview or message hooks. It sits
        // in the collapsed "Random pick settings" accordion, which only hides it (display: none), so the
        // element exists at boot and opening the accordion later needs no re-attach.
        const bans = gradioApp().querySelector("#pb_bans input, #pb_bans textarea");
        if (bans) {
            setPlainTokensOnly(bans);
            attachPopup(bans);
        } else console.warn("[PromptBlocks] Bans box not found: #pb_bans (management tab not built?)");

        // Section 45: the negative prompt boxes (Forge's ui_toprow.py: elem_id "<tab>_neg_prompt"). Popup
        // only: negative prompts are expanded server-side already; no preview / message hooks here, so
        // typing in them never touches the positive box's preview.
        for (const id of ["txt2img_neg_prompt", "img2img_neg_prompt"]) {
            const ta = gradioApp().querySelector(`#${id} textarea`);
            if (ta) attachPopup(ta);
            else console.warn("[PromptBlocks] textarea not found:", id);
        }

        // Section 45: the management tab's Text box (#pb_text) and the sub-block Text boxes
        // (#pb_sub_text_<i>). Full popup (sub-block / slot lists too). Accepting an item dispatches
        // `input`, which the Save marker's listener on #pb_left sees. All rows are rendered at boot (the
        // Sub-blocks accordion only hides them); should one be rendered (or replaced) later, it is attached
        // when it first gets focus.
        const TAB_TEXT_SEL = '#pb_text, [id^="pb_sub_text_"]';
        const tabTextField = wrap => wrap.querySelector("textarea, input");
        const wraps = [...gradioApp().querySelectorAll(TAB_TEXT_SEL)];
        for (const wrap of wraps) {
            const el = tabTextField(wrap);
            if (el) attachPopup(el);
        }
        const found = wraps.filter(tabTextField).map(w => w.id);
        const notFound = [];
        if (!found.includes("pb_text")) notFound.push("#pb_text");
        if (!found.some(id => id.startsWith("pb_sub_text_"))) notFound.push("#pb_sub_text_*");
        if (notFound.length) {
            console.warn("[PromptBlocks] tab Text box(es) not found at boot: " + notFound.join(", ") +
                " (management tab not built?)");
        }
        document.addEventListener("focusin", e => {
            const el = e.target;
            if (!(el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement) || attached.has(el)) return;
            const wrap = el.closest(TAB_TEXT_SEL);
            if (!wrap || tabTextField(wrap) !== el) return;
            // The field's own focus listener missed this focus event: fetch the data now.
            if (attachPopup(el)) refetchData();
        }, true);
        console.log("[PromptBlocks] autocomplete ready");
    });
})();
