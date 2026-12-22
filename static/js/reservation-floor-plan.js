"use strict";

document.querySelectorAll("[data-floor-plan-form]").forEach((form) => {
    const t = (text) => typeof gettext === "function" ? gettext(text) : text;
    const choice = form.elements.preferred_table;
    const status = form.querySelector("[data-plan-status]");
    const floors = form.querySelector("[data-plan-floors]");
    const canvas = form.querySelector("[data-plan-areas]");
    const selection = form.querySelector("[data-plan-selection]");
    const submit = form.querySelector("[data-table-submit]");
    const auto = form.querySelector("[data-plan-auto]");
    const fields = ["starts_at", "party_size", "area", "seating_need", "duration_minutes"]
        .map((name) => form.elements[name]).filter(Boolean);
    let areas = [], activeFloor = null, sequence = 0, zoom = 1, autoSelected = false;
    let timer, controller, notice = "";

    function node(tag, className, text) {
        const item = document.createElement(tag);
        if (className) item.className = className;
        if (text) item.textContent = text;
        return item;
    }
    function placed(item, x, y, width, height) {
        item.style.left = `${x}%`; item.style.top = `${y}%`;
        if (width !== undefined) item.style.width = `${width}%`;
        if (height !== undefined) item.style.height = `${height}%`;
        return item;
    }
    function decor(scene, className, text, x, y, width, height) {
        const item = placed(node("div", className, text), x, y, width, height);
        item.setAttribute("aria-hidden", "true"); scene.append(item); return item;
    }
    function updateSelection() {
        const table = areas.flatMap((area) => area.tables.map((row) => ({...row, area})))
            .find((row) => String(row.id) === choice.value);
        const code = form.querySelector("[data-selection-code]");
        const tags = form.querySelector("[data-selection-tags]");
        tags.replaceChildren();
        if (table) {
            code.textContent = `${t("Bàn")} ${table.code}`;
            selection.textContent = `${table.area.floor_label} · ${table.area.name}`;
            tags.append(node("span", "", `${table.capacity} ${t("chỗ ngồi")}`), node("span", "", table.position_label));
        } else {
            code.textContent = autoSelected ? t("Cơm Quê chọn giúp") : t("Chưa chọn bàn");
            selection.textContent = autoSelected ? t("Nhà hàng sẽ bố trí bàn phù hợp với số khách của bạn.") : t("Bấm vào một bàn còn trống trên sơ đồ.");
        }
        form.querySelector("[data-ticket-choice]").classList.toggle("has-selection", Boolean(table) || autoSelected);
        auto.classList.toggle("is-active", autoSelected);
        auto.setAttribute("aria-pressed", String(autoSelected));
        submit.disabled = Boolean(choice.disabled && choice.value) || (!choice.value && !autoSelected);
        canvas.querySelectorAll("[data-table-id]").forEach((button) => {
            const selected = button.dataset.tableId === choice.value;
            button.classList.toggle("is-selected", selected);
            button.setAttribute("aria-pressed", String(selected));
        });
    }
    function tableButton(table, area, x, y, width) {
        const free = table.state === "available";
        const label = free ? t("Còn trống") : table.state === "too_small" ? t("Không đủ chỗ") : t("Không còn trống");
        const shape = table.capacity <= 4 ? "is-round" : "is-long";
        const state = free ? "is-free" : table.state === "too_small" ? "is-small" : "is-busy";
        const button = placed(node("button", `or-plan-table ${shape} ${state}`), x, y, width);
        button.type = "button"; button.dataset.tableId = String(table.id); button.disabled = !free;
        button.title = `${table.code} · ${area.name} · ${table.position_label} · ${table.capacity} ${t("chỗ")} · ${label}`;
        button.setAttribute("aria-label", button.title);
        const seats = table.capacity <= 2 ? ["top-a", "bottom-a"] : table.capacity <= 4
            ? ["top-a", "bottom-a", "left-a", "right-a"] : table.capacity <= 6
                ? ["top-a", "top-b", "bottom-a", "bottom-b", "left-a", "right-a"]
                : ["top-a", "top-b", "bottom-a", "bottom-b", "left-a", "left-b", "right-a", "right-b"];
        for (const place of seats) {
            const chair = node("i", `or-table-chair chair-${place}`); chair.setAttribute("aria-hidden", "true"); button.append(chair);
        }
        const surface = node("span", "or-table-surface");
        surface.append(node("strong", "", table.code), node("span", "or-table-capacity", `${table.capacity} ${t("chỗ")}`));
        button.append(surface, node("span", "or-table-check", "✓"));
        button.addEventListener("click", () => { choice.value = String(table.id); autoSelected = false; updateSelection(); });
        return button;
    }
    function placements(area) {
        const occupied = new Set(area.tables.filter((row) => row.column && row.row).map((row) => `${row.column}:${row.row}`));
        const suggested = [[2, 2], [5, 2], [2, 5], [5, 5]];
        for (let row = 1; row <= 12; row++) for (let col = 1; col <= 6; col++) suggested.push([col, row]);
        return area.tables.map((table) => {
            if (table.column && table.row) return table;
            const place = suggested.find(([col, row]) => !occupied.has(`${col}:${row}`));
            if (!place) return {...table, column: null, row: null};
            occupied.add(`${place[0]}:${place[1]}`);
            return {...table, column: place[0], row: place[1], illustrative: true};
        });
    }
    function updateZoom() {
        canvas.querySelectorAll(".or-plan-scene").forEach((scene) => { scene.style.width = `${zoom * 100}%`; });
        form.querySelector("[data-zoom-label]").textContent = `${Math.round(zoom * 100)}%`;
        form.querySelector('[data-plan-zoom="out"]').disabled = zoom <= 1;
        form.querySelector('[data-plan-zoom="in"]').disabled = zoom >= 2;
    }
    function render() {
        floors.replaceChildren(); canvas.replaceChildren();
        const levels = new Map(areas.map((area) => [area.floor, area.floor_label]));
        if (!levels.has(activeFloor)) activeFloor = areas[0]?.floor ?? null;
        for (const [floor, label] of levels) {
            const count = areas.filter((area) => area.floor === floor).reduce((total, area) => total + area.tables.length, 0);
            floors.add(new Option(`${label} · ${count} ${t("bàn")}`, String(floor)));
        }
        floors.value = activeFloor === null ? "" : String(activeFloor);
        const floorAreas = areas.filter((area) => area.floor === activeFloor).sort((a, b) => b.tables.length - a.tables.length || a.id - b.id);
        if (!floorAreas.length) { updateSelection(); updateZoom(); return; }
        const scroll = node("div", "or-plan-scroll"); scroll.tabIndex = 0; scroll.setAttribute("role", "region");
        scroll.setAttribute("aria-label", `${t("Sơ đồ bàn")} · ${levels.get(activeFloor)}`);
        const scene = node("div", "or-plan-scene"); scene.dataset.sceneFloor = String(activeFloor);
        if (form.dataset.planModelUrl) {
            const artwork = node("img", "or-scene-art");
            artwork.alt = ""; artwork.setAttribute("aria-hidden", "true");
            artwork.src = form.dataset.planModelUrl;
            artwork.addEventListener("error", () => { artwork.remove(); scene.classList.remove("has-illustrated-model"); });
            scene.classList.add("has-illustrated-model"); scene.append(artwork);
        }
        decor(scene, "or-scene-brand", `CƠM QUÊ  /  ${levels.get(activeFloor).toLocaleUpperCase()}`, 30, 5, 40);
        decor(scene, "or-scene-wall wall-top", "", 4, 11, 92, .8);
        decor(scene, "or-scene-wall wall-bottom", "", 4, 80, 92, .8);
        decor(scene, "or-scene-wall wall-left", "", 4, 11, .8, 70);
        decor(scene, "or-scene-wall wall-right", "", 95.2, 11, .8, 70);
        decor(scene, "or-scene-reception", activeFloor === 0 ? t("QUẦY ĐÓN KHÁCH") : t("GÓC TRÀ & NƯỚC"), 72, 85, 21, 8);
        decor(scene, "or-scene-stairs", `↗ ${t("CẦU THANG")}`, 6, 85, 17, 8);
        decor(scene, "or-scene-door", activeFloor === 0 ? t("CỬA VÀO") : t("LỐI LÊN LẦU"), 40, 79, 20, 13);
        decor(scene, "or-scene-plant", "", 7, 14, 4, 6); decor(scene, "or-scene-plant", "", 89, 72, 4, 6);
        const rows = Math.ceil(floorAreas.length / 2);
        floorAreas.forEach((area, index) => {
            let box;
            if (floorAreas.length === 1) box = {x: 6, y: 18, w: 88, h: 58};
            else if (floorAreas.length === 2) box = index === 0 ? {x: 6, y: 18, w: 58, h: 58} : {x: 70, y: 18, w: 24, h: 58};
            else box = {x: 6 + (index % 2) * 46, y: 18 + Math.floor(index / 2) * (58 / rows), w: 42, h: 54 / rows};
            decor(scene, `or-scene-zone ${index ? "is-private" : ""}`, "", box.x, box.y - 2, box.w, box.h + 3);
            decor(scene, "or-scene-zone-title", area.name, box.x, box.y - 2, box.w);
            if (index === 0) decor(scene, "or-scene-aisle", t("LỐI ĐI"), box.x + box.w / 2 - 4, box.y + 10, 8, box.h - 15);
            else decor(scene, "or-scene-partition", "", box.x - 3, box.y - 2, .7, box.h + 3);
            if (area.window_side) {
                const left = area.window_side === "left", top = area.window_side === "top";
                decor(scene, `or-scene-window ${top ? "is-horizontal" : ""}`, t("CỬA SỔ"), top ? box.x + 5 : left ? box.x - 2 : box.x + box.w,
                    top ? box.y + 3 : box.y + 8, top ? box.w - 10 : 1.8, top ? 2.4 : box.h - 15);
            }
            const tables = placements(area), gridRows = Math.max(6, ...tables.map((row) => (row.row || 0) + 1));
            for (const table of tables) {
                if (!table.column || !table.row) continue;
                scene.append(tableButton(table, area, box.x + box.w * (table.column - .5) / 6,
                    box.y + box.h * (table.row - .5) / gridRows, floorAreas.length > 2 ? 9 : 12));
            }
        });
        scroll.append(scene); canvas.append(scroll);
        const freeCount = floorAreas.reduce((count, area) => count + area.tables.filter((table) => table.state === "available").length, 0);
        status.textContent = `${freeCount} ${t("bàn còn trống phù hợp")} · ${levels.get(activeFloor)}.${notice}`;
        updateSelection(); updateZoom();
    }
    async function load() {
        const request = ++sequence, previous = choice.value;
        if (form.elements.seating_need.value && form.elements.seating_need.value !== "STANDARD") {
            areas = []; choice.replaceChildren(new Option(t("Nhà hàng xác nhận bố trí bàn"), "")); choice.disabled = false; autoSelected = true;
            status.textContent = t("Ghép bàn hoặc phòng riêng cần nhà hàng xác nhận bố trí."); render(); return;
        }
        if (!form.elements.starts_at.value || !form.elements.party_size.value) return;
        choice.disabled = true; updateSelection(); status.textContent = t("Đang kiểm tra bàn còn trống…");
        controller?.abort(); controller = new AbortController();
        const params = new URLSearchParams(); for (const field of fields) params.set(field.name, field.value);
        try {
            const response = await fetch(`${form.dataset.floorPlanUrl}?${params}`, {headers: {Accept: "application/json"}, signal: controller.signal, cache: "no-store"});
            const data = await response.json(); if (request !== sequence) return;
            if (!response.ok) throw new Error(Object.values(data.errors || {}).flat().map((error) => error.message).join(" ") || t("Kiểm tra lại giờ đến và số khách."));
            areas = data.areas;
            const available = areas.flatMap((area) => area.tables.filter((table) => table.state === "available").map((table) => ({...table, area})));
            choice.replaceChildren(new Option(t("Chọn một bàn trên sơ đồ"), ""));
            for (const row of available) choice.add(new Option(`${row.code} · ${row.area.floor_label} · ${row.position_label} · ${row.capacity} ${t("chỗ")}`, String(row.id)));
            const retained = available.find((row) => String(row.id) === previous);
            if (retained) { choice.value = previous; if (activeFloor === null) activeFloor = retained.area.floor; }
            choice.disabled = false;
            status.textContent = available.length ? `${available.length} ${t("bàn còn trống phù hợp với cuộc hẹn.")}` : t("Không còn bàn phù hợp. Thử đổi giờ đến hoặc số khách.");
            notice = "";
            if (previous && !retained) { autoSelected = false; notice = ` ${t("Bàn đã chọn không còn phù hợp. Vui lòng chọn lại.")}`; }
            render();
        } catch (error) {
            if (request !== sequence || error.name === "AbortError") return;
            choice.disabled = false; status.textContent = error.message || t("Không tải được sơ đồ. Vui lòng thử lại."); updateSelection();
        }
    }
    for (const field of fields) field.addEventListener("input", () => { ++sequence; controller?.abort(); clearTimeout(timer); timer = setTimeout(load, 300); });
    choice.addEventListener("change", () => {
        autoSelected = false;
        const selectedArea = areas.find((area) => area.tables.some((table) => String(table.id) === choice.value));
        if (selectedArea && selectedArea.floor !== activeFloor) { activeFloor = selectedArea.floor; zoom = 1; render(); }
        else updateSelection();
    });
    floors.addEventListener("change", () => {
        const selectedArea = areas.find((area) => String(area.floor) === floors.value);
        if (!selectedArea) return;
        activeFloor = selectedArea.floor;
        zoom = 1;
        render();
    });
    auto.addEventListener("click", () => { choice.value = ""; autoSelected = true; updateSelection(); });
    form.querySelectorAll("[data-plan-zoom]").forEach((button) => button.addEventListener("click", () => {
        zoom = button.dataset.planZoom === "fit" ? 1 : Math.max(1, Math.min(2, zoom + (button.dataset.planZoom === "in" ? .25 : -.25)));
        updateZoom(); if (zoom === 1) canvas.querySelector(".or-plan-scroll")?.scrollTo({left: 0, top: 0});
    }));
    form.addEventListener("submit", (event) => { if (submit.disabled) { event.preventDefault(); status.textContent = t("Chọn một bàn còn trống hoặc để Cơm Quê chọn giúp bạn."); } });
    setInterval(() => { if (!document.hidden) load(); }, 30000);
    load();
});
