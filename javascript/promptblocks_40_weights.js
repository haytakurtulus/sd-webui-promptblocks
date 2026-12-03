// PromptBlocks weight chart (design notes section 44): the read-only "Weights" panel below the block browser
// of the management tab. Everything inside #pb_weights .pb-w-root is built here (inline SVG, no Gradio events)
// and only while the panel is visible. Numbers come from /promptblocks/blocks (effective `weight`, `chance`
// as a fraction of the block's category); this file only adds them up. Names and categories are user data:
// they are set through textContent / attributes, never as HTML.
(() => {
    const PB = window.PromptBlocks = window.PromptBlocks || {};

    const SVG_NS = "http://www.w3.org/2000/svg";
    const R = 96;  // pie radius in the 200 x 200 viewBox
    const HINT = "Hover or focus a slice to see its block.";

    const st = {
        root: null, visible: false, ui: null, drawnKey: null,
        category: null, chosen: false,   // chosen: the user picked the category (kept across reopening)
        separate: false, grid: false,
        hot: null,                       // highlighted entry: "b:<name>", "grey" or null
        model: null, entries: new Map(), // entry key -> {paths: [...], rows: [...]}
    };

    // ---------- small helpers ----------

    function el(tag, cls, text) {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined) e.textContent = text;
        return e;
    }

    function svg(tag, attrs) {
        const e = document.createElementNS(SVG_NS, tag);
        for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
        return e;
    }

    function num(x) {
        return String(Number(x.toPrecision(6)));
    }

    function percent(fraction) {
        const p = fraction * 100;
        if (p > 0 && p < 0.01) return "<0.01%";
        return String(Number(p.toFixed(p < 10 ? 2 : 1))) + "%";
    }

    function plural(n, word) {
        return n + " " + word + (n === 1 ? "" : "s");
    }

    // Distinct slice colours: golden-angle hue steps, three lightness levels (readable on dark and light).
    function color(i) {
        const hue = (25 + i * 137.508) % 360;
        return `hsl(${hue.toFixed(1)}, 65%, ${[54, 64, 44][i % 3]}%)`;
    }

    // Same letters as pb_core.browser.tile_initials.
    function initials(name) {
        if (!name) return "?";
        const first = name[0].toUpperCase();
        for (let i = 1; i < name.length; i++) {
            if (name[i] === "_" && i + 1 < name.length && name[i + 1] !== "_") return first + name[i + 1].toUpperCase();
            if (/\p{Lu}/u.test(name[i])) return first + name[i];
        }
        const second = name[1] || "";
        return first + (second !== "_" ? second.toLowerCase() : "");
    }

    // Thumbnail (lazy) or an initials tile; a thumbnail that cannot be loaded becomes the tile too.
    function thumbEl(b) {
        const tile = () => {
            const t = el("span", "pb-w-thumb pb-w-tile", initials(b.name));
            let hue = 0;
            for (const ch of b.name) hue = (hue * 31 + ch.codePointAt(0)) % 360;
            t.style.background = `hsl(${hue}, 35%, 42%)`;
            return t;
        };
        if (!b.thumb) return tile();
        const img = el("img", "pb-w-thumb");
        img.loading = "lazy";
        img.alt = "";
        img.addEventListener("error", () => img.replaceWith(tile()), { once: true });
        img.src = `/promptblocks/thumb/${encodeURIComponent(b.name)}?v=${b.thumb}`;
        return img;
    }

    // ---------- data ----------

    function allBlocks() {
        const data = PB.core.pb.data;
        const found = [];
        for (const [name, b] of Object.entries((data && data.blocks) || {})) {
            if (!b || typeof b !== "object" || typeof b.category !== "string" || !b.category) continue;
            found.push({ name, category: b.category, active: b.active !== false, weight: b.weight,
                         chance: b.chance || 0, thumb: b.thumb_v });
        }
        return found;
    }

    // [[category, number of active blocks], ...] sorted by name; only categories with an active block.
    function categoryCounts(blocks) {
        const counts = new Map();
        for (const b of blocks) if (b.active) counts.set(b.category, (counts.get(b.category) || 0) + 1);
        return [...counts].sort((x, y) => (x[0] < y[0] ? -1 : 1));
    }

    function initialCategory(counts) {
        const input = gradioApp().querySelector("#pb_category input");
        const form = input ? (input.value || "").trim() : "";
        if (counts.some(c => c[0] === form)) return form;
        let best = null;
        for (const c of counts) if (!best || c[1] > best[1]) best = c;
        return best ? best[0] : null;
    }

    function buildModel(blocks, category) {
        const byName = (x, y) => (x.name < y.name ? -1 : 1);
        const byWeight = (x, y) => y.weight - x.weight || byName(x, y);
        const mine = blocks.filter(b => b.category === category);
        const active = mine.filter(b => b.active);
        const changed = active.filter(b => b.weight !== 1).sort(byWeight);
        changed.forEach((b, i) => { b.color = color(i); });
        const grey = active.filter(b => b.weight === 1).sort(byName);
        return {
            active, changed, grey,
            greyTotal: grey.reduce((sum, b) => sum + b.chance, 0),
            offChanged: mine.filter(b => !b.active && b.weight !== 1).sort(byWeight),
            off: mine.length - active.length,
        };
    }

    // ---------- card + highlight ----------

    function entry(key) {
        if (!st.entries.has(key)) st.entries.set(key, { paths: [], rows: [] });
        return st.entries.get(key);
    }

    function blockByKey(key) {
        const m = st.model;
        if (!m || !key || !key.startsWith("b:")) return null;
        const name = key.slice(2);
        return m.active.find(b => b.name === name) || m.offChanged.find(b => b.name === name) || null;
    }

    function fillCard(key) {
        const card = st.ui.card;
        card.replaceChildren();
        const m = st.model;
        const b = blockByKey(key);
        const text = el("div", "pb-w-card-text");
        if (b) {
            text.append(el("div", "pb-w-card-name", b.name),
                el("div", "pb-w-card-info", `weight ${num(b.weight)}` + (b.active ? `, ${percent(b.chance)}` : " (off)")));
            card.append(thumbEl(b), text);
        } else if (key === "grey" && m && m.grey.length) {
            const n = m.grey.length;
            // "142 blocks, weight 1, 0.22% each, 31.8% total" on two lines.
            text.append(el("div", "pb-w-card-name", `${plural(n, "block")}, weight 1,`),
                el("div", "pb-w-card-info", n === 1 ? percent(m.greyTotal)
                    : `${percent(m.grey[0].chance)} each, ${percent(m.greyTotal)} total`));
            card.append(el("span", "pb-w-thumb pb-w-tile pb-w-grey-tile", String(n)), text);
        } else {
            card.append(el("div", "pb-w-card-hint", HINT));
        }
    }

    function unmark() {
        if (!st.ui) return;
        st.ui.root.querySelectorAll(".pb-w-hot").forEach(e => e.classList.remove("pb-w-hot"));
        if (st.ui.outline) st.ui.outline.replaceChildren();
    }

    function mark() {
        unmark();
        const b = blockByKey(st.hot);
        // A grey block without its own slice highlights the grey one.
        const sliceKey = b && b.active && b.weight === 1 && !st.separate ? "grey" : st.hot;
        for (const r of (st.entries.get(st.hot) || { rows: [] }).rows) r.classList.add("pb-w-hot");
        for (const p of (st.entries.get(sliceKey) || { paths: [] }).paths) {
            p.classList.add("pb-w-hot");
            // The frame is a copy on top, so neighbouring slices do not cover it.
            const frame = p.cloneNode(false);
            for (const a of [...frame.attributes]) {
                if (!["d", "cx", "cy", "r"].includes(a.name)) frame.removeAttribute(a.name);
            }
            frame.setAttribute("class", "pb-w-frame");
            st.ui.outline.append(frame);
        }
    }

    function setHot(key) {
        if (!st.ui || key === st.hot) return;
        st.hot = key;
        mark();
        fillCard(key);
    }

    function keyOf(target) {
        const e = target instanceof Element ? target.closest("[data-w]") : null;
        return e && st.root.contains(e) ? e.getAttribute("data-w") : null;
    }

    // ---------- drawing ----------

    function buildSkeleton() {
        const ui = { root: st.root };
        ui.select = el("select", "pb-w-select");
        ui.select.setAttribute("aria-label", "Category");
        ui.select.addEventListener("change", () => {
            st.category = ui.select.value;
            st.chosen = true;
            st.grid = false;
            draw();
        });
        ui.body = el("div", "pb-w-body");
        ui.pie = el("div", "pb-w-pie");
        ui.equal = el("div", "pb-w-equal");
        ui.card = el("div", "pb-w-card");
        const label = el("label", "pb-w-check");
        ui.check = el("input");
        ui.check.type = "checkbox";
        ui.check.checked = st.separate;
        ui.check.addEventListener("change", () => {
            st.separate = ui.check.checked;
            draw();
        });
        label.append(ui.check, el("span", "", "Show every block separately"));
        ui.grid = el("div", "pb-w-grid");
        ui.grid.hidden = true;
        ui.listTitle = el("div", "pb-w-title");
        ui.list = el("div", "pb-w-list");
        ui.foot = el("div", "pb-w-foot");
        ui.body.append(ui.pie, ui.equal, ui.card, label, ui.grid, ui.listTitle, ui.list, ui.foot);
        ui.empty = el("div", "pb-w-empty", "Loading…");
        ui.body.hidden = true;
        ui.select.hidden = true;
        st.root.replaceChildren(ui.select, ui.empty, ui.body);
        st.ui = ui;
    }

    function slicePath(from, to) {
        const point = f => {
            const a = f * 2 * Math.PI - Math.PI / 2;
            return `${(100 + R * Math.cos(a)).toFixed(4)} ${(100 + R * Math.sin(a)).toFixed(4)}`;
        };
        return `M 100 100 L ${point(from)} A ${R} ${R} 0 ${to - from > 0.5 ? 1 : 0} 1 ${point(to)} Z`;
    }

    function drawPie(m) {
        const slices = m.changed.map(b => ({ key: "b:" + b.name, frac: b.chance, fill: b.color, block: b }));
        if (st.separate) {
            m.grey.forEach((b, i) => slices.push({ key: "b:" + b.name, frac: b.chance, block: b,
                                                   cls: i % 2 ? "pb-w-grey2" : "pb-w-grey" }));
        } else if (m.grey.length) {
            slices.push({ key: "grey", frac: m.greyTotal, cls: "pb-w-grey pb-w-click" });
        }
        const pic = svg("svg", { viewBox: "0 0 200 200", role: "group", "aria-label": "Chances in this category" });
        pic.classList.add("pb-w-svg");
        let at = 0;
        for (const s of slices) {
            const end = at + s.frac;
            // An arc over the whole circle has equal end points and would not be painted.
            const e = s.frac > 0.99999 ? svg("circle", { cx: 100, cy: 100, r: R })
                : svg("path", { d: slicePath(at, end) });
            at = end;
            e.setAttribute("class", "pb-w-slice" + (s.cls ? " " + s.cls : ""));
            if (s.fill) {
                e.setAttribute("fill", s.fill);
                // The separating line gets thinner with the slice, so it never hides a tiny one.
                e.style.strokeWidth = Math.min(0.8, s.frac * 60).toFixed(3);
            }
            e.setAttribute("data-w", s.key);
            if (s.key === "grey") {
                e.setAttribute("role", "button");
                e.setAttribute("aria-label", `${plural(m.grey.length, "block")}, weight 1, ${percent(s.frac)}`);
            } else {
                e.setAttribute("role", "img");
                e.setAttribute("aria-label", `${s.block.name}, weight ${num(s.block.weight)}, ${percent(s.frac)}`);
            }
            entry(s.key).paths.push(e);
            pic.append(e);
        }
        st.ui.outline = svg("g", { "pointer-events": "none" });
        pic.append(st.ui.outline);
        st.ui.pie.replaceChildren(pic);
    }

    function drawGrid() {
        const ui = st.ui, m = st.model;
        const open = st.grid && !st.separate && m.grey.length > 0;
        const scroll = ui.grid.scrollTop;
        ui.grid.hidden = !open;
        for (const b of m.grey) entry("b:" + b.name).rows = [];
        ui.grid.replaceChildren(...(open ? m.grey : []).map(b => {
            const cell = el("div", "pb-w-cell");
            cell.setAttribute("data-w", "b:" + b.name);
            cell.title = b.name;
            cell.append(thumbEl(b), el("div", "pb-w-cell-name", b.name));
            entry("b:" + b.name).rows.push(cell);
            return cell;
        }));
        ui.grid.scrollTop = scroll;
        for (const p of (st.entries.get("grey") || { paths: [] }).paths) p.setAttribute("aria-expanded", String(open));
        rove(ui.grid);
    }

    function drawList(m) {
        const ui = st.ui;
        const scroll = ui.list.scrollTop;
        const rows = [...m.changed, ...m.offChanged].map(b => {
            const row = el("div", "pb-w-row" + (b.active ? "" : " pb-w-off"));
            row.setAttribute("data-w", "b:" + b.name);
            const swatch = el("span", "pb-w-swatch");
            if (b.active) swatch.style.background = b.color;
            const name = el("span", "pb-w-name", b.name + (b.active ? "" : " (off)"));
            name.title = b.name;
            row.append(swatch, name, el("span", "pb-w-num", num(b.weight)),
                el("span", "pb-w-pct", b.active ? percent(b.chance) : ""));
            entry("b:" + b.name).rows.push(row);
            return row;
        });
        ui.listTitle.hidden = ui.list.hidden = !rows.length;
        ui.listTitle.textContent = `Weight is not 1 (${rows.length})`;
        ui.list.replaceChildren(...rows);
        ui.list.scrollTop = scroll;
        rove(ui.list);
    }

    // One tab stop per group (a pie of 150 slices must not be 150 tab stops); arrow keys move inside it.
    function groupItems(box) {
        return [...box.querySelectorAll("[data-w]")];
    }

    function rove(box, current) {
        const items = groupItems(box);
        const stop = current || items[0];
        for (const i of items) i.setAttribute("tabindex", i === stop ? "0" : "-1");
    }

    function groupOf(target) {
        return [st.ui.pie, st.ui.grid, st.ui.list].find(g => g.contains(target)) || null;
    }

    function draw() {
        const ui = st.ui;
        if (!ui || !PB.core.pb.data) return;
        st.drawnKey = PB.core.pb.dataKey;
        // Focus and highlight inside a redrawn group go back to the same block afterwards.
        const focused = document.activeElement;
        const focusGroup = focused instanceof Element ? groupOf(focused) : null;
        const focusKey = focusGroup ? keyOf(focused) : null;
        const hot = st.hot;

        const blocks = allBlocks();
        const counts = categoryCounts(blocks);
        if (!counts.some(c => c[0] === st.category)) {
            st.category = initialCategory(counts);
            st.chosen = false;
        }
        const optionKey = JSON.stringify(counts);
        if (ui.optionKey !== optionKey) {
            ui.optionKey = optionKey;
            ui.select.replaceChildren(...counts.map(([c, n]) => {
                const o = el("option", "", `${c} (${n})`);
                o.value = c;
                return o;
            }));
        }
        st.entries = new Map();
        ui.select.hidden = ui.body.hidden = !counts.length;
        ui.empty.hidden = !!counts.length;
        if (!counts.length) {
            ui.empty.textContent = "No active blocks in any category.";
            for (const box of [ui.pie, ui.grid, ui.list]) box.replaceChildren();
            ui.outline = null;
            st.model = null;
            st.hot = null;
            return;
        }
        ui.select.value = st.category;
        const m = st.model = buildModel(blocks, st.category);
        drawPie(m);
        rove(ui.pie);
        ui.equal.textContent = m.changed.length ? "" : `All blocks equal: 1 in ${m.grey.length}`;
        ui.equal.hidden = !!m.changed.length;
        drawGrid();
        drawList(m);
        ui.foot.textContent = `${plural(m.off, "inactive block")}. Base chance from weights; bans can change it.`;

        if (focusKey) {
            const again = groupItems(focusGroup).find(e => e.getAttribute("data-w") === focusKey);
            if (again) {
                rove(focusGroup, again);
                again.focus({ preventScroll: true });
            }
        }
        st.hot = (hot === "grey" ? m.grey.length && !st.separate : blockByKey(hot)) ? hot : null;
        mark();
        fillCard(st.hot);
    }

    // ---------- events (delegated: they survive every redraw) ----------

    function toggleGrid() {
        st.grid = !st.grid;
        drawGrid();
        mark();
    }

    function onKey(e) {
        const key = keyOf(e.target);
        if (!key || e.ctrlKey || e.metaKey || e.altKey) return;  // Ctrl+Enter = Save
        if (key === "grey" && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            toggleGrid();
            return;
        }
        const steps = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
        const group = groupOf(e.target);
        if (!group || !Object.prototype.hasOwnProperty.call(steps, e.key)) return;
        e.preventDefault();
        const items = groupItems(group);
        const next = items[(items.indexOf(e.target) + steps[e.key] + items.length) % items.length];
        rove(group, next);
        next.focus();
    }

    function onLeave() {
        // Back to the focused entry's card, else to the hint.
        setHot(keyOf(document.activeElement));
    }

    // ---------- open / close ----------

    async function opened() {
        // Every opening (and returning to the tab) refetches; the answer is drawn by the onData listener.
        buildSkeleton();
        if (!st.chosen) st.category = null;
        st.drawnKey = null;
        const ok = await PB.core.refetchDataFresh();
        if (!ok && st.ui && st.drawnKey === null) st.ui.empty.textContent = "Could not load the block data.";
    }

    function closed() {
        st.root.replaceChildren();
        st.ui = null;
        st.hot = null;
        st.model = null;
        st.entries = new Map();
    }

    function setup() {
        st.root = gradioApp().querySelector("#pb_weights .pb-w-root");
        if (!st.root) {
            console.warn("[PromptBlocks] weight panel not found");
            return;
        }
        st.root.addEventListener("pointerover", e => {
            const key = keyOf(e.target);
            if (key) setHot(key);
            else onLeave();
        });
        st.root.addEventListener("pointerleave", onLeave);
        st.root.addEventListener("focusin", e => {
            const key = keyOf(e.target);
            if (key) setHot(key);
        });
        st.root.addEventListener("focusout", e => {
            if (!(e.relatedTarget instanceof Element && st.root.contains(e.relatedTarget))) setHot(null);
        });
        st.root.addEventListener("click", e => {
            if (keyOf(e.target) === "grey") toggleGrid();
        });
        st.root.addEventListener("keydown", onKey);
        // Fresh data that differs from what is drawn (30_tab refetches after gallery / status / form changes).
        PB.core.onData(() => {
            if (st.visible && PB.core.pb.dataKey !== st.drawnKey) draw();
        });
        // Refresh after a hand edit of weights only: no observed element changes.
        const refresh = gradioApp().querySelector("#pb_refresh_btn");
        if (refresh) refresh.addEventListener("click", () => { if (st.visible) PB.core.refetchDataFresh(); });
        // Visible = the accordion is open and the tab is shown; the accordion only toggles display.
        new ResizeObserver(() => {
            const visible = st.root.getClientRects().length > 0;
            if (visible === st.visible) return;
            st.visible = visible;
            if (visible) opened();
            else closed();
        }).observe(st.root);
    }

    PB.weights = { setup };
})();
