"use strict";

const root = document.documentElement;
const views = [...document.querySelectorAll(".view")];
const navLinks = [...document.querySelectorAll(".navigation a")];
const themeButtons = [...document.querySelectorAll("[data-theme-choice]")];
const fileInput = document.querySelector("#files");
const fileDrop = document.querySelector("#file-drop");
const fileList = document.querySelector("#file-list");
const uploadStatus = document.querySelector("#upload-status");
const historyList = document.querySelector("#history-list");
const exportDialog = document.querySelector("#export-dialog");
const exportStatus = document.querySelector("#export-status");
const model = ZunamiModel;
const dateTime = new Intl.DateTimeFormat("ru", { dateStyle: "medium", timeStyle: "short" });
const numberFormat = new Intl.NumberFormat("ru", { maximumFractionDigits: 1 });
const plural = new Intl.PluralRules("ru");
const svgNs = "http://www.w3.org/2000/svg";
const themes = {
  light: {
    group: "#f4edfc", groupStroke: "#e5d7f0", groupText: "#64517b", countBg: "#e9dcf9",
    card: "#fff", cardStroke: "#d9c9e8", cardText: "#2b2041", iconBg: "#eee2fb", icon: "#8251bc",
    criticalBg: "#fff0f5", criticalBorder: "#e9a1b7", criticalIcon: "#bb4870", edge: "#a989ca",
    arrow: "#9474b9", inactive: "#9b8ea8", shadow: "#322048",
  },
  dark: {
    group: "#2a2039", groupStroke: "#493657", groupText: "#d8bee9", countBg: "#48345e",
    card: "#352748", cardStroke: "#5b4370", cardText: "#f3e7fb", iconBg: "#47335d", icon: "#d1a7f4",
    criticalBg: "#4b293f", criticalBorder: "#965776", criticalIcon: "#f49abb", edge: "#a986c7",
    arrow: "#c2a4de", inactive: "#a497b4", shadow: "#0d0813",
  },
};

const originals = new WeakMap();
let generating = false;
let attachments = [];
let attachedGraph = null;
let history = readStorage("zunami.history.v2", []);
if (!Array.isArray(history)) history = [];
let currentView = "";
let previewRecord = null;
let previewReturn = "home";
let zoom = { home: 100, preview: 100 };
let selectedNode = { home: null, preview: null };
let nextId = 0;
let plotId = 0;
let reading = false;
let toastTimer;
let exportRecord = null;
let exportRunning = false;

function readStorage(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function storeValue(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

function svg(tag, attributes = {}) {
  const element = document.createElementNS(svgNs, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  return element;
}

function icon(name) {
  const element = svg("svg", { class: "icon", "aria-hidden": "true" });
  element.append(svg("use", { href: "#i-" + name }));
  return element;
}

function element(tag, className, content) {
  const result = document.createElement(tag);
  if (className) result.className = className;
  if (content !== undefined) result.textContent = content;
  return result;
}

function button(label, iconName, className, action) {
  const item = element("button", className);
  item.type = "button";
  if (iconName) item.append(icon(iconName));
  item.append(document.createTextNode(label));
  item.addEventListener("click", action);
  return item;
}

function setTheme(theme) {
  root.dataset.theme = theme;
  for (const item of themeButtons) item.setAttribute("aria-pressed", String(item.dataset.themeChoice === theme));
  if (currentView === "home" || currentView === "preview") renderCurrentGraph();
  if (currentView === "history") renderHistory();
}

for (const item of themeButtons) {
  item.addEventListener("click", () => {
    setTheme(item.dataset.themeChoice);
    storeValue("zunami.theme.v2", item.dataset.themeChoice);
  });
}

function updateRoute() {
  const requested = location.hash.slice(1) || "home";
  const target = views.find((view) => view.id === requested) ?? document.querySelector("#error");
  const hadRoute = Boolean(currentView);
  if (requested === "preview" && currentView === "home") previewReturn = "home";
  if (currentView === "preview" && target.id !== "preview") {
    previewRecord = null;
    previewReturn = "home";
    zoom.preview = 100;
    selectedNode.preview = null;
  }
  currentView = target.id;
  document.querySelector(".shell").dataset.view = currentView;
  for (const view of views) view.hidden = view !== target;
  for (const link of navLinks) {
    if (link.hash === "#" + currentView) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (currentView === "history") renderHistory();
  if (currentView === "home" || currentView === "preview") renderCurrentGraph();
  window.scrollTo(0, 0);
  if (hadRoute) target.querySelector("h1").focus({ preventScroll: true });
}

function settings() {
  return {
    mode: document.querySelector('[name="profile"]:checked').value,
    format: document.querySelector('[name="format"]:checked').value,
    inactive: document.querySelector('[name="inactive"]').checked,
    connections: document.querySelector('[name="connections"]').checked,
    critical: document.querySelector('[name="critical"]').checked,
  };
}

function liveRecord() {
  const demo = !attachments.length;
  return {
    name: attachments.find((file) => file.graph)?.name ?? (demo ? "Демо-схема" : "Загрузка"),
    graph: attachedGraph ?? (demo ? model.starter : { nodes: [], edges: [] }),
    settings: settings(),
    demo,
  };
}

function plottedRecord() {
  return currentView === "preview" && previewRecord ? previewRecord : liveRecord();
}

function countWithNoun(count, nouns) {
  return count + " " + (nouns[plural.select(count)] ?? nouns.other);
}

const nodeNouns = { one: "узел", few: "узла", many: "узлов", other: "узла" };
const edgeNouns = { one: "связь", few: "связи", many: "связей", other: "связи" };
const fileNouns = { one: "файл", few: "файла", many: "файлов", other: "файла" };

function shapeLayout(groups, columns) {
  const width = 199;
  const verticalGap = 31;
  const horizontalGap = 42;
  const outer = 13;
  const cardHeight = 43;
  const step = 55;
  const top = 43;
  const boxes = [];
  const positions = new Map();
  let y = outer;

  for (let index = 0; index < groups.length; index += columns) {
    const row = groups.slice(index, index + columns);
    const height = top + Math.max(1, ...row.map((group) => group[1].length)) * step;
    row.forEach(([label, nodes, ip], column) => {
      const rowOffset = (columns - row.length) * (width + horizontalGap) / 2;
      const x = outer + rowOffset + column * (width + horizontalGap);
      const box = { x, y, width, height, label, nodes, ip };
      boxes.push(box);
      nodes.forEach((node, slot) => {
        positions.set(node.id, { x: x + 12, y: y + top + slot * step, w: width - 24, h: cardHeight, box });
      });
    });
    y += height + verticalGap;
  }
  return {
    boxes, positions,
    width: outer * 2 + columns * width + (columns - 1) * horizontalGap,
    height: y - verticalGap + outer,
  };
}

function ellipseText(value, maxLength) {
  const characters = Array.from(value);
  return characters.length > maxLength ? characters.slice(0, maxLength - 1).join("") + "…" : value;
}

function plotText(value, attributes) {
  const text = svg("text", attributes);
  text.textContent = value;
  return text;
}

function pathForEdge(from, to) {
  const fy = from.y + from.h / 2;
  const ty = to.y + to.h / 2;
  if (from === to) {
    const x = from.x + from.w;
    return "M" + x + " " + (fy - 8) + " C" + (x + 25) + " " + (fy - 20) + " " +
      (x + 25) + " " + (fy + 20) + " " + x + " " + (fy + 8);
  }
  if (from.box === to.box || from.box.x === to.box.x) {
    const x = from.x + from.w;
    const targetX = to.x + to.w;
    const side = Math.max(x, targetX) + 22;
    return "M" + x + " " + fy + " C" + side + " " + fy + " " + side + " " + ty + " " + targetX + " " + ty;
  }
  const direction = from.x < to.x ? 1 : -1;
  const x = direction === 1 ? from.x + from.w : from.x;
  const targetX = direction === 1 ? to.x : to.x + to.w;
  const gap = Math.min(115, Math.abs(x - targetX) / 2);
  return "M" + x + " " + fy + " C" + (x + direction * gap) + " " + fy + " " + (targetX - direction * gap) + " " + ty + " " + targetX + " " + ty;
}

function drawGroup(box, palette) {
  const group = svg("g");
  group.append(svg("rect", { x: box.x, y: box.y, width: box.width, height: box.height, rx: 14, fill: palette.group, stroke: palette.groupStroke, "fill-opacity": .89 }));
  group.append(plotText(ellipseText(box.label, 23), { x: box.x + 13, y: box.y + 24, fill: palette.groupText, "font-size": 13, "font-weight": 700 }));
  group.append(svg("rect", { x: box.x + box.width - 33, y: box.y + 11, width: 21, height: 17, rx: 7, fill: palette.countBg }));
  group.append(plotText(String(box.nodes.length), { x: box.x + box.width - 22.5, y: box.y + 23, fill: palette.groupText, "font-size": 10, "font-weight": 700, "text-anchor": "middle" }));
  if (box.ip) {
    const title = svg("title");
    title.textContent = box.label + " · " + box.ip;
    group.append(title);
    if (!box.nodes.length) {
      group.append(plotText(ellipseText(box.ip, 24), { x: box.x + 13, y: box.y + 55, fill: palette.groupText, "font-size": 12 }));
    }
  }
  return group;
}

function drawNode(node, position, palette, critical, interactive) {
  const { x, y, w, h } = position;
  const important = critical && model.isCritical(node);
  const ink = important ? palette.criticalIcon : palette.icon;
  const nodeGraphic = svg("g", { transform: "translate(" + x + " " + y + ")", opacity: node.active ? 1 : .62 });
  if (interactive) {
    nodeGraphic.setAttribute("class", "graph-node");
    nodeGraphic.setAttribute("tabindex", "0");
    nodeGraphic.setAttribute("role", "button");
    nodeGraphic.setAttribute("aria-label", "Сведения об узле " + node.name);
    nodeGraphic.setAttribute("data-node", node.id);
  }
  const title = svg("title");
  title.textContent = node.name + " · " + node.host;
  nodeGraphic.append(title);
  nodeGraphic.append(svg("rect", { x: 0, y: 2, width: w, height: h, rx: 10, fill: palette.shadow, opacity: .07 }));
  nodeGraphic.append(svg("rect", {
    class: "node-box", width: w, height: h, rx: 10, fill: important ? palette.criticalBg : palette.card,
    stroke: important ? palette.criticalBorder : palette.cardStroke,
    "stroke-dasharray": node.active ? "none" : "4 3",
  }));
  nodeGraphic.append(svg("rect", { x: 9, y: 9, width: 25, height: 25, rx: 7, fill: important ? palette.criticalBorder : palette.iconBg, "fill-opacity": important ? .34 : 1 }));
  nodeGraphic.append(svg("path", {
    d: "m21.5 14 6 3.5v7l-6 3.5-6-3.5v-7l6-3.5Zm-6 3.5 6 3.5 6-3.5m-6 3.5v7",
    fill: "none", stroke: ink, "stroke-width": 1.15, "stroke-linecap": "round", "stroke-linejoin": "round",
  }));
  nodeGraphic.append(plotText(ellipseText(node.name, 20), { x: 42, y: 26, fill: palette.cardText, "font-size": 12, "font-weight": 650 }));
  if (important || !node.active) nodeGraphic.append(svg("circle", { cx: w - 9, cy: 9, r: 3, fill: important ? ink : palette.inactive }));
  return nodeGraphic;
}

function createPlot(data, config, maxColumns, palette, interactive) {
  const layout = shapeLayout(data.groups, Math.min(data.groups.length, maxColumns));
  const graph = svg("svg", {
    class: "graph-svg", viewBox: "0 0 " + layout.width + " " + layout.height,
    width: layout.width, height: layout.height, "font-family": "system-ui, sans-serif",
  });
  const markerName = "edge-arrow-" + ++plotId;
  const marker = svg("marker", {
    id: markerName, viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 6, markerHeight: 6, orient: "auto",
  });
  marker.append(svg("path", { d: "M0 0L8 4 0 8Z", fill: palette.arrow }));
  const definitions = svg("defs");
  definitions.append(marker);
  graph.append(definitions);

  for (const [index, box] of layout.boxes.entries()) {
    const group = drawGroup(box, palette);
    if (interactive) {
      group.classList.add("plot-group");
      group.style.setProperty("--enter-delay", Math.min(index, 5) * 32 + "ms");
    }
    graph.append(group);
  }
  for (const { source, target, protocol, port } of data.edges) {
    const link = svg("path", {
      d: pathForEdge(layout.positions.get(source), layout.positions.get(target)),
      fill: "none", stroke: palette.edge, "stroke-width": 1.5, "marker-end": "url(#" + markerName + ")", opacity: .85,
      ...(interactive ? { class: "plot-link", pathLength: 1 } : {}),
    });
    if (port !== undefined) {
      const title = svg("title");
      title.textContent = protocol + ":" + port;
      link.append(title);
    }
    graph.append(link);
  }
  for (const [index, node] of data.nodes.entries()) {
    const tile = drawNode(node, layout.positions.get(node.id), palette, config.critical, interactive);
    if (interactive) tile.style.setProperty("--enter-delay", 65 + Math.min(index, 10) * 24 + "ms");
    graph.append(tile);
  }
  return { graph, width: layout.width, height: layout.height };
}

function renderNodeDetails(host, graphData, view) {
  const details = document.querySelector(view === "home" ? "#node-details-home" : "#node-details-full");
  const node = graphData.nodes.find((entry) => entry.id === selectedNode[view]);
  details.hidden = !node;
  for (const target of host.querySelectorAll(".graph-node")) {
    const active = target.dataset.node === node?.id;
    target.setAttribute("aria-pressed", String(active));
    target.classList.toggle("is-selected", active);
  }
  if (!node) {
    details.replaceChildren();
    return;
  }
  const close = button("", "close", "icon-button", () => {
    selectedNode[view] = null;
    renderNodeDetails(host, graphData, view);
    [...host.querySelectorAll(".graph-node")].find((item) => item.dataset.node === node.id)?.focus();
  });
  close.setAttribute("aria-label", "Закрыть сведения об узле");
  details.replaceChildren(element("strong", null, node.name),
    element("span", null, "Хост: " + node.host),
    ...(node.ip ? [element("span", null, "IP: " + node.ip)] : []),
    element("span", null, model.nodeSeverityLabel(node)),
    element("span", null, node.active ? "Активен" : "Неактивен"), close);
}

function renderGraph(host, data, config, view, animate) {
  host.dataset.renderWidth = String(host.clientWidth);
  if (!data.groups.length) {
    host.replaceChildren(element("p", "graph-empty", "Нет видимых узлов. Проверьте настройки видимости."));
    renderNodeDetails(host, data, view);
    return;
  }

  const available = Math.max(200, host.clientWidth - 28);
  const columns = available >= 612 ? 3 : available >= 380 ? 2 : 1;
  const { graph, width } = createPlot(data, config, columns, themes[root.dataset.theme], true);
  const stage = element("div", "graph-stage");
  graph.style.setProperty("--graph-width", Math.round(Math.min(width, available) * zoom[view] / 100) + "px");
  if (zoom[view] > 100) {
    graph.style.width = "var(--graph-width)";
    stage.classList.add("has-zoom");
  }
  if (animate) graph.classList.add("graph-enter");
  stage.append(graph);
  host.replaceChildren(stage);
  renderNodeDetails(host, data, view);

  const handleNode = (event) => {
    const target = event.target.closest("[data-node]");
    if (!target || (event.type === "keydown" && ![" ", "Enter"].includes(event.key))) return;
    if (event.type === "keydown") event.preventDefault();
    selectedNode[view] = selectedNode[view] === target.dataset.node ? null : target.dataset.node;
    renderNodeDetails(host, data, view);
  };
  graph.addEventListener("click", handleNode);
  graph.addEventListener("keydown", handleNode);
}

function setCount(id, count, nouns) {
  document.getElementById(id + "-count").textContent = count;
  document.getElementById(id + "-label").textContent = nouns[plural.select(count)] ?? nouns.other;
}

function renderCurrentGraph(animate = true) {
  const view = currentView;
  const record = plottedRecord();
  const data = model.partition(record.graph, record.settings);
  const host = document.querySelector(view === "home" ? "#graph-home" : "#graph-full");
  document.querySelector("#" + view + " .zoom-reset").textContent = zoom[view] + "%";
  if (view === "home") {
    const pill = document.querySelector("#source-pill");
    pill.textContent = record.demo ? "Демо-данные" : attachedGraph ? "Ваши данные" : "Схема недоступна";
    pill.dataset.live = String(Boolean(attachedGraph));
    document.querySelector("#diagram-description").textContent = model.layouts[record.settings.mode];
    document.querySelector("#format-value").textContent = record.settings.format;
    document.querySelector("#options-value").textContent =
      [record.settings.inactive, record.settings.connections, record.settings.critical].filter(Boolean).length;
    setCount("node", data.nodes.length, nodeNouns);
    setCount("edge", data.edges.length, edgeNouns);
    document.querySelector(".legend-dot").parentElement.hidden = !record.settings.critical;
    const canExport = data.groups.length || (record.graph.hosts && record.settings.format !== "PNG");
    document.querySelector("#generate").disabled = generating || !canExport;
    document.querySelector("#export").disabled = !canExport;
  } else {
    document.querySelector("#full-description").textContent = record.name + " · " + model.layouts[record.settings.mode];
  }
  renderGraph(host, data, record.settings, view, animate);
}

const graphObserver = new ResizeObserver((entries) => {
  for (const { target } of entries) {
    if (!target.clientWidth || Number(target.dataset.renderWidth) === target.clientWidth) continue;
    if ((target.id === "graph-home" && currentView === "home") || (target.id === "graph-full" && currentView === "preview")) {
      renderCurrentGraph(false);
    }
  }
});
for (const host of document.querySelectorAll(".graph-scroll")) graphObserver.observe(host);

for (const item of document.querySelectorAll("[data-zoom]")) {
  item.addEventListener("click", () => {
    const current = zoom[currentView];
    const action = item.dataset.zoom;
    zoom[currentView] = action === "reset" ? 100 : Math.min(200, Math.max(60, current + (action === "in" ? 20 : -20)));
    renderCurrentGraph(false);
  });
}

function formatSize(bytes) {
  if (bytes < 1024) return bytes + " Б";
  if (bytes < 1048576) return numberFormat.format(bytes / 1024) + " КБ";
  return numberFormat.format(bytes / 1048576) + " МБ";
}

function showStatus(target, text, state) {
  target.hidden = !text;
  target.textContent = text;
  if (state) target.dataset.status = state;
  else target.removeAttribute("data-status");
  if (target === uploadStatus) fileDrop.dataset.feedback = state || (reading ? "busy" : "idle");
}

function toast(text, state = "success") {
  const region = document.querySelector("#toast");
  window.clearTimeout(toastTimer);
  const item = element("div", "toast");
  item.dataset.status = state;
  item.append(icon(state === "success" ? "check" : "info"), document.createTextNode(text));
  region.replaceChildren(item);
  toastTimer = window.setTimeout(() => region.replaceChildren(), 3600);
}

function remember(entries) {
  history = [...entries, ...history].slice(0, 24);
  if (currentView === "history") renderHistory();
  return storeValue("zunami.history.v2", history);
}

function renderFiles() {
  fileList.hidden = !attachments.length;
  document.querySelector("#queue-empty").hidden = attachments.length > 0;
  fileList.replaceChildren(...attachments.map((entry) => {
    const row = element("li", "file-row");
    const text = element("div");
    const name = element("strong", null, entry.name);
    name.title = entry.name;
    const message = entry.error ?? entry.csvMessage ?? (entry.graph
      ? formatSize(entry.size) + " · " + countWithNoun(entry.graph.nodes.length, nodeNouns)
      : "Читаем файл…");
    text.append(name, element("small", null, message));
    const remove = button("", "close", "icon-button", () => {
      attachments = attachments.filter((item) => item.key !== entry.key);
      updateCsvFiles();
      recomputeFiles();
      summarizeFiles();
    });
    remove.disabled = reading;
    remove.setAttribute("aria-label", "Убрать «" + entry.name + "»");
    if (entry.error) row.dataset.status = "error";
    row.append(icon(entry.error ? "critical" : "file"), text, remove);
    return row;
  }));
}

function recomputeFiles() {
  const graphs = attachments.filter((item) => item.graph).map((item) => item.graph);
  attachedGraph = graphs.length ? model.merge(graphs) : null;
  if (graphs.length === 1 && attachedGraph.hosts) {
    const files = attachments.filter(item => item.graph || item.csvAccepted).map(item => item.file);
    originals.set(attachedGraph, files);
  }
  renderFiles();
  if (currentView === "home" || (currentView === "preview" && !previewRecord)) renderCurrentGraph();
}

function updateCsvFiles() {
  const csvFiles = attachments.filter((item) => item.csvText !== undefined);
  const tables = new Map(csvFiles.map((entry) => [entry.name.toLowerCase(), entry.csvText]));
  const missing = model.networkCsvNames.filter((name) => !tables.has(name));
  let graph;
  let error;
  let pending;
  if (tables.size < csvFiles.length) {
    error = "В комплекте CSV нужен один файл каждого вида.";
  } else if (missing.length) {
    pending = "Добавьте " + missing.join(", ") + ".";
  } else {
    try {
      graph = model.parseNetworkCsv(tables);
    } catch (problem) {
      error = problem.message;
    }
  }
  for (const entry of csvFiles) {
    entry.graph = entry.name.toLowerCase() === "hosts.csv" ? graph : undefined;
    entry.error = error;
    entry.csvMessage = pending ?? (graph ? formatSize(entry.size) + " · Комплект CSV" : undefined);
    entry.csvAccepted = Boolean(graph);
  }
}

function summarizeFiles() {
  const valid = attachments.filter((item) => item.graph || item.csvAccepted);
  const invalid = attachments.filter((item) => item.error).length;
  const unresolved = valid.reduce((total, item) => total + (item.graph?.unresolved ?? 0), 0);
  const pending = attachments.find((item) => item.csvText !== undefined && !item.error && !item.csvAccepted)?.csvMessage;
  if (pending) {
    showStatus(uploadStatus, "Комплект CSV пока неполный. " + pending, "warning");
    return;
  }
  if (invalid && !valid.length) {
    showStatus(uploadStatus, "Ошибка: файлы не прикреплены.", "error");
  } else if (invalid || unresolved) {
    const ignored = unresolved ? " Пропущено связей без найденного узла: " + unresolved + "." : "";
    const errors = invalid ? " С ошибками: " + invalid + "." : "";
    showStatus(uploadStatus, "Принято: " + valid.length + "." + errors + ignored, "warning");
  } else if (valid.length) {
    showStatus(uploadStatus, "Успешно: прикреплено " + countWithNoun(valid.length, fileNouns) + ".", "success");
  } else {
    showStatus(uploadStatus, "");
  }
}

async function attachFiles(fileSelection) {
  const files = Array.from(fileSelection);
  if (!files.length || reading) return;
  const additional = files.slice(0, Math.max(0, model.limits.files - attachments.length));
  const tooMany = files.length > additional.length;
  if (!additional.length) {
    showStatus(uploadStatus, "Можно прикрепить до " + model.limits.files + " файлов. Уберите один из списка.", "error");
    return;
  }

  reading = true;
  const picker = document.querySelector("#pick-files");
  picker.disabled = true;
  const batch = additional.map((file) => ({ key: nextId++, file, name: file.name, size: file.size }));
  attachments.push(...batch);
  renderFiles();
  showStatus(uploadStatus, "Читаем файлы…");

  for (const [index, file] of additional.entries()) {
    const entry = batch[index];
    try {
      if (!/\.(json|csv|ya?ml|tsv)$/i.test(file.name)) throw Error("Выберите файл JSON, CSV или YAML (.yaml, .yml).");
      if (!file.size) throw Error("Файл пуст.");
      if (file.size > model.limits.bytes) throw Error("Размер файла превышает 5 МБ.");
      const content = await file.text();
      if (model.networkCsvNames.includes(file.name.toLowerCase())) {
        entry.csvText = content;
      } else {
        const graph = model.parseDocument(content, file.name);
        model.merge([...attachments.filter((item) => item.graph).map((item) => item.graph), graph]);
        entry.graph = graph;
      }
    } catch (error) {
      entry.error = error instanceof Error ? error.message : "Не удалось прочитать файл.";
    }
  }

  reading = false;
  picker.disabled = false;
  updateCsvFiles();
  const timestamp = Date.now();
  const savedSettings = settings();
  const entries = batch.filter((entry) => entry.csvText === undefined).map((entry) => ({
    name: entry.name, timestamp, type: "file", graph: entry.graph, error: entry.error,
    size: entry.size, settings: savedSettings, demo: false,
  }));
  if (batch.some((entry) => entry.csvAccepted)) {
    const csvFiles = attachments.filter((entry) => entry.csvAccepted);
    entries.push({
      name: "Комплект CSV", timestamp, type: "file", graph: csvFiles.find((entry) => entry.graph).graph,
      size: csvFiles.reduce((total, entry) => total + entry.size, 0), settings: savedSettings, demo: false,
    });
  }
  if (entries.length) remember(entries);
  recomputeFiles();
  summarizeFiles();
  if (tooMany) {
    const suffix = " В списке можно оставить до " + model.limits.files + " файлов.";
    showStatus(uploadStatus, uploadStatus.textContent + suffix, "warning");
  }
}

document.querySelector("#pick-files").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  attachFiles(fileInput.files);
  fileInput.value = "";
});
fileDrop.addEventListener("dragover", (event) => {
  event.preventDefault();
  if (!reading) fileDrop.classList.add("is-dragging");
});
fileDrop.addEventListener("dragleave", (event) => {
  if (!fileDrop.contains(event.relatedTarget)) fileDrop.classList.remove("is-dragging");
});
fileDrop.addEventListener("drop", (event) => {
  event.preventDefault();
  fileDrop.classList.remove("is-dragging");
  attachFiles(event.dataTransfer.files);
});
window.addEventListener("dragover", (event) => {
  if (event.dataTransfer.types.includes("Files")) event.preventDefault();
});
window.addEventListener("drop", (event) => {
  if (event.dataTransfer.types.includes("Files")) event.preventDefault();
});

function openRecord(entry) {
  previewRecord = entry;
  previewReturn = "history";
  zoom.preview = 100;
  selectedNode.preview = null;
  location.hash = "preview";
}

function renderHistory() {
  document.querySelector("#history-empty").hidden = history.length > 0;
  historyList.replaceChildren(...history.map((entry) => {
    const item = element("li", "panel history-item");
    const visual = element("span", "section-icon");
    visual.append(icon(entry.type === "file" ? "file" : "graph"));
    const copy = element("div", "history-meta");
    const title = element("h2", null, entry.name);
    const date = dateTime.format(entry.timestamp);
    const status = entry.error ? "Ошибка: " + entry.error
      : entry.type === "file" ? formatSize(entry.size) + " · Успешно прикреплён"
        : model.layouts[entry.settings.mode] + " · " + countWithNoun(entry.graph.nodes.length, nodeNouns);
    copy.append(title, element("p", null, date + " · " + status));
    const badge = element("span", "status-chip", entry.error ? "Ошибка" : "Готово ✓");
    if (entry.error) badge.dataset.status = "error";
    copy.append(badge);
    item.append(visual, copy);
    if (entry.graph) {
      const actions = element("div", "history-actions");
      actions.append(button("Открыть", "eye", "button button-outline", () => openRecord(entry)));
      actions.append(button("Скачать", "download", "button button-outline", () => openExport(entry)));
      const thumbnail = element("div", "history-preview");
      const data = model.partition(entry.graph, entry.settings);
      if (data.groups.length) {
        const { graph } = createPlot(data, entry.settings, 3, themes[root.dataset.theme], false);
        graph.setAttribute("aria-hidden", "true");
        thumbnail.append(graph);
      }
      item.append(actions, thumbnail);
    }
    return item;
  }));
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

async function drawingBlob(record) {
  const data = model.partition(record.graph, record.settings);
  if (!data.groups.length) throw Error("В схеме нет видимых элементов для PNG.");
  const { graph, width, height } = createPlot(data, record.settings, 3, themes.light, false);
  graph.prepend(svg("rect", { width, height, fill: "#fbf9fe" }));
  const drawing = new XMLSerializer().serializeToString(graph);
  const resource = URL.createObjectURL(new Blob([drawing], { type: "image/svg+xml;charset=utf-8" }));
  try {
    const image = new Image();
    image.src = resource;
    await image.decode();
    const scale = Math.min(2, 6000 / Math.max(width, height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(width * scale);
    canvas.height = Math.ceil(height * scale);
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve, reject) => {
      canvas.toBlob((blob) => {
        if (blob) resolve(blob);
        else reject(Error("Не удалось создать PNG."));
      }, "image/png");
    });
  } finally {
    URL.revokeObjectURL(resource);
  }
}

async function plantUml(record) {
  if (record.puml) return record.puml;
  const { graph, settings } = record;
  // Demo and legacy node tables have no v1 host inventory.
  if (!graph.hosts || graph.nodes.some(node => !node.hostId)) {
    return model.toPlantUml(graph, settings);
  }
  const profiles = { host: "hosts", service: "services", severity: "criticality" };
  const profile = profiles[settings.mode];
  const body = new FormData();
  body.append("profile", profile);
  const files = originals.get(graph);
  if (files && settings.connections) {
    if (files.length === 1) {
      body.append("file", files[0]);
    } else {
      for (const file of files) body.append("file_list", file, file.name.toLowerCase());
    }
  } else {
    // Rebuild v1 for merged inputs, filtered diagrams and restored history.
    const network = {
      schema_version: graph.schemaVersion || "1.0",
      hosts: graph.hosts,
      services: graph.nodes.map(node => ({
        id: node.serviceId, name: node.name, host_id: node.hostId, criticality: node.severity,
      })),
      links: settings.connections ? graph.edges.map(edge => ({
        from_service_id: edge.source, to_service_id: edge.target, protocol: edge.protocol, port: edge.port,
      })) : [],
    };
    body.append("file", new Blob([JSON.stringify(network)], { type: "application/json" }), "network.json");
  }
  let response;
  try {
    response = await fetch("/api/generate", { method: "POST", body, signal: AbortSignal.timeout(30000) });
  } catch {
    throw Error("Нет ответа от сервера генерации. Проверьте подключение и повторите.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(data?.detail) ? data.detail[0]?.msg : data?.detail;
    throw Error(detail || "Ошибка сервера генерации (HTTP " + response.status + ").");
  }
  if (data?.status !== "success" || data.profile !== profile || typeof data.puml !== "string" || !data.puml.trim()) {
    throw Error("Сервер не вернул схему PlantUML.");
  }
  return data.puml;
}

function openExport(record) {
  exportRecord = record;
  showStatus(exportStatus, "");
  for (const control of exportDialog.querySelectorAll("[data-download]")) {
    control.hidden = record.settings.format !== "Оба" && control.dataset.download !== record.settings.format;
  }
  exportDialog.showModal();
}

for (const control of exportDialog.querySelectorAll("[data-download]")) {
  control.addEventListener("click", async () => {
    if (exportRunning) return;
    exportRunning = true;
    const record = exportRecord;
    const extension = control.dataset.download === "PNG" ? "png" : "puml";
    const choices = [...exportDialog.querySelectorAll("[data-download]")];
    choices.forEach((choice) => { choice.disabled = true; });
    try {
      const blob = extension === "png" ? await drawingBlob(record)
        : new Blob([await plantUml(record)], { type: "text/plain;charset=utf-8" });
      downloadBlob(blob, "zunami-" + record.settings.mode + "." + extension);
      if (exportRecord === record) showStatus(exportStatus, "Файл готов к скачиванию.", "success");
    } catch (error) {
      if (exportRecord === record) showStatus(exportStatus, "Ошибка экспорта: " + error.message, "error");
    } finally {
      exportRunning = false;
      choices.forEach((choice) => { choice.disabled = false; });
    }
  });
}

document.querySelector("#get-example").addEventListener("click", () => {
  const file = new Blob([JSON.stringify(model.example, null, 2) + "\n"], { type: "application/json" });
  downloadBlob(file, "zunami-example.json");
});
document.querySelector("#generate").addEventListener("click", async (event) => {
  if (generating) return;
  const control = event.currentTarget;
  generating = true;
  control.disabled = true;
  const result = liveRecord();
  const title = result.demo ? "Демо-схема"
    : attachments.filter((entry) => entry.graph).length > 1 ? "Объединённая схема" : result.name;
  try {
    result.puml = await plantUml(result);
  } catch (error) {
    toast(error.message, "error");
    return;
  } finally {
    generating = false;
    renderCurrentGraph(false);
  }
  const saved = remember([{ ...result, name: title, type: "diagram", timestamp: Date.now() }]);
  toast(saved ? "Схема готова. Она добавлена в историю." : "Схема готова. История сохранится до закрытия страницы.", saved ? "success" : "warning");
});
document.querySelector("#export").addEventListener("click", () => openExport(liveRecord()));
document.querySelector("#return-from-preview").addEventListener("click", () => { location.hash = previewReturn; });
document.querySelector("#reload-page").addEventListener("click", () => location.reload());
document.querySelector(".settings-panel").addEventListener("change", (event) => {
  if (event.target.name === "format") {
    renderCurrentGraph(false);
  } else {
    selectedNode.home = null;
    renderCurrentGraph();
  }
});
window.addEventListener("hashchange", updateRoute);

setTheme(readStorage("zunami.theme.v2", "light") === "dark" ? "dark" : "light");
updateRoute();
