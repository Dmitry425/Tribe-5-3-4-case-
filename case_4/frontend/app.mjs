import { monitorApi } from "./api.mjs";
import { apiBase, topologyUrl } from "./config.mjs";
import { icon } from "./icons.mjs";
import { cpuText, formatBytes, updateCharts } from "./charts.mjs";
import {
  badge, buildTree, highlight, kindLabel, measurable, objectLink, renderTree, updateDots,
} from "./inventory.mjs";

import { createWorkspace } from "./workspace.mjs";

const api = monitorApi(apiBase);
const el = id => document.getElementById(id);
const latestById = new Map();
let inventory = buildTree([]);
let catalogSignature;
let selectedId;
let period = 15 * 60_000;
let history;
let activeRequest;
let refreshing = false;
let cursor = 0;
let online = false;
let toastTimer;
const checked = new Map();
const workspace = createWorkspace({
  api, latestById, checked, select,
  catalog: () => inventory.treeById, selected: () => selectedId,
  online: () => online,
});

function remember(id, latest) {
  latestById.set(id, latest);
  checked.set(id, Date.now());
}

el("topology").href = topologyUrl;
const offset = new Date().toTimeString().slice(12, 17);
el("zone").textContent = "Местное время · UTC" + offset.slice(0, 3) + ":" + offset.slice(3);

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  for (const button of document.querySelectorAll("button[data-theme]")) {
    button.setAttribute("aria-pressed", String(button.dataset.theme === theme));
  }
  if (history) drawCharts();
  workspace.theme();
}

function savedTheme() {
  const saved = localStorage.getItem("zunami.theme.v2");
  if (saved == null) return localStorage.getItem("zunami-theme") || "light";
  return saved === '"dark"' ? "dark" : "light";
}

setTheme(savedTheme());
window.addEventListener("pageshow", () => setTheme(savedTheme()));
window.addEventListener("storage", event => {
  if (event.key === "zunami.theme.v2") setTheme(savedTheme());
});
for (const button of document.querySelectorAll("button[data-theme]")) {
  button.onclick = () => {
    setTheme(button.dataset.theme);
    localStorage.setItem("zunami.theme.v2", JSON.stringify(button.dataset.theme));
  };
}

function toast(message, error = false) {
  clearTimeout(toastTimer);
  el("toast").textContent = message;
  el("toast").classList.toggle("failure", error);
  el("toast").hidden = false;
  toastTimer = setTimeout(() => { el("toast").hidden = true; }, 4500);
}

el("export").onclick = async () => {
  el("export").disabled = true;
  try {
    const file = await api.topologyFile();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = file.name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    toast("Топология экспортирована в topology.json");
  } catch (error) {
    toast(error.message, true);
  } finally {
    el("export").disabled = false;
  }
};

function renderLists() {
  updateDots(latestById);
  workspace.update();
  const problems = [];
  let unknown = 0;
  for (const item of inventory.treeById.values()) {
    if (!measurable(item)) continue;
    const latest = latestById.get(item.id);
    if (!latest) unknown++;
    else if (latest.status !== "ok") problems.push(item);
  }
  const priority = { high_cpu: 0, stopped: 1, no_data: 2 };
  const rank = item => priority[latestById.get(item.id).status];
  problems.sort((a, b) => rank(a) - rank(b));
  el("total").textContent = catalogSignature == null ? "—" : problems.length;
  let note = problems.length ? "Объекты, требующие внимания" : "Нет активных предупреждений";
  if (unknown) note += " · Без ответа: " + unknown;
  if (!online) note = "Нет связи. Показаны последние полученные состояния.";
  el("issue-note").textContent = note;
  renderLinks("issue-list", problems);
  const selected = inventory.treeById.get(selectedId);
  if (selected && !measurable(selected)) renderLinks("child-list", selected.children);
}

function renderLinks(id, items) {
  const list = el(id);
  const version = JSON.stringify(items.map(item => [
    item.id, item.name, item.kind, latestById.get(item.id)?.status, Boolean(latestById.get(item.id)?.sample),
  ]));
  if (version === list.dataset.version) return;
  list.dataset.version = version;
  list.replaceChildren();
  for (const item of items) {
    list.append(objectLink(item, latestById.get(item.id), id === "issue-list" ? workspace.open : select));
  }
  if (!items.length && id === "child-list") list.textContent = "Дочерних объектов нет";
}

function renderCard(item) {
  const measured = measurable(item);
  el("intro").hidden = true;
  el("object").hidden = false;
  el("kind").textContent = kindLabel(item);
  el("name").textContent = item.name;
  el("symbol").replaceChildren(icon(item.kind));
  el("id").textContent = item.id;
  el("parent").textContent = inventory.treeById.get(item.parent_id)?.name ?? "—";
  el("time-field").hidden = !measured;
  el("interval-field").hidden = !measured;
  el("children").hidden = measured;
  el("child-count").textContent = item.children.length;
  el("metrics").hidden = !measured;
  el("diagnose").hidden = !measured;
  el("status").replaceChildren();
  el("notice").hidden = true;
  if (!measured) return;
  const latest = latestById.get(item.id);
  const sample = latest?.sample;
  if (latest) el("status").append(badge(latest));
  else el("status").textContent = activeRequest ? "Загрузка…" : "Нет ответа";
  el("time").textContent = sample ? new Date(sample.observed_at).toLocaleString("ru-RU") : "—";
  el("interval").textContent = latest ? latest.interval_seconds + " с" : "—";
  el("cpu").textContent = cpuText(sample?.cpu_pct);
  el("ram").textContent = formatBytes(sample?.memory_used_bytes);
  if (latest?.status === "no_data" && sample) {
    el("notice").hidden = false;
    el("notice").textContent = sample.runtime_state === "running" && sample.cpu_pct == null && sample.memory_used_bytes == null
      ? "Последняя точка не содержит показателей."
      : "Данные устарели. Показан последний полученный замер.";
  }
}

function drawCharts() {
  updateCharts(history, latestById.get(selectedId)?.interval_seconds);
}

function resetHistory() {
  const end = Date.now();
  history = { start: end - period, end, points: [], message: "Загрузка…" };
  drawCharts();
}

async function loadHistory(id, signal, full) {
  const end = Date.now();
  const start = end - period;
  // Перечитываем хвост окна с запасом на запоздавшие точки.
  // Раз в минуту и при ручном обновлении проверяем всё окно.
  const reload = full || !history.checked || end - history.checked >= 60_000;
  const from = reload ? start : Math.max(start, history.end - 60_000);
  const points = await api.history(id, new Date(from).toISOString(), new Date(end).toISOString(), signal);
  signal.throwIfAborted();
  const earlier = history.points.filter(point => {
    const time = Date.parse(point.observed_at);
    return time >= start && time < from;
  });
  return { start, end, points: earlier.concat(points), checked: reload ? end : history.checked };
}

async function loadSelection(full = false) {
  const item = inventory.treeById.get(selectedId);
  if (!item || !measurable(item) || activeRequest) return;
  const request = new AbortController();
  activeRequest = request;
  if (!history) {
    renderCard(item);
    resetHistory();
  }
  const [last, series] = await Promise.allSettled([
    api.latest(item.id, request.signal),
    loadHistory(item.id, request.signal, full),
  ]);
  if (request.signal.aborted) return;
  activeRequest = null;
  if (last.status === "fulfilled") remember(item.id, last.value);
  else latestById.delete(item.id);
  if (series.status === "fulfilled") history = series.value;
  else {
    history = { ...history, points: [], checked: null, message: "Не удалось загрузить историю" };
  }
  renderCard(item);
  drawCharts();
  renderLists();
  if (last.status === "rejected" || series.status === "rejected") {
    el("notice").hidden = false;
    el("notice").textContent = "Не все данные доступны. Повторим запрос автоматически.";
  }
}

function select(id, reveal = false) {
  activeRequest?.abort();
  activeRequest = null;
  history = null;
  selectedId = id;
  if (el("issues").matches(":popover-open")) el("issues").hidePopover();
  highlight(id, reveal);
  sessionStorage.setItem("zunami-object", id);
  const item = inventory.treeById.get(id);
  if (measurable(item)) loadSelection(true);
  else {
    renderCard(item);
    renderLists();
  }
}

for (const button of el("periods").children) {
  button.onclick = () => {
    period = Number(button.dataset.min) * 60_000;
    for (const other of el("periods").children) {
      other.setAttribute("aria-pressed", String(other === button));
    }
    select(selectedId);
  };
}

function syncCatalog(items) {
  const signature = JSON.stringify(items);
  if (signature === catalogSignature) return;
  catalogSignature = signature;
  inventory = buildTree(items);
  for (const id of latestById.keys()) {
    if (!inventory.treeById.has(id)) latestById.delete(id);
  }
  for (const id of checked.keys()) if (!inventory.treeById.has(id)) checked.delete(id);
  renderTree(inventory.roots, select);
  if (!items.length) {
    activeRequest?.abort();
    activeRequest = null;
    history = null;
    selectedId = null;
    el("intro").hidden = false;
    el("intro").textContent = "В каталоге пока нет объектов";
    for (const id of ["object", "metrics", "children"]) el(id).hidden = true;
    return;
  }
  const previous = inventory.treeById.get(selectedId ?? sessionStorage.getItem("zunami-object"));
  const item = previous ?? items.find(measurable) ?? items[0];
  select(item.id);
}

async function refreshStatuses() {
  const others = Array.from(inventory.treeById.values()).filter(item =>
    measurable(item) && item.id !== selectedId);
  // Пока нет группового latest, обходим большой каталог частями.
  const count = Math.min(12, others.length);
  for (let i = 0; i < count; i += 3) {
    const batch = [];
    for (let j = i; j < Math.min(i + 3, count); j++) {
      batch.push(others[cursor % others.length]);
      cursor++;
    }
    await Promise.all(batch.map(async item => {
      if (item.id === selectedId) return;
      try {
        const latest = await api.latest(item.id);
        if (item.id !== selectedId) remember(item.id, latest);
      } catch {
        if (item.id !== selectedId) latestById.delete(item.id);
      }
    }));
  }
  renderLists();
}

function connection(label, state) {
  const server = el("server");
  if (server.textContent !== label) server.textContent = label;
  server.className = state;
  online = state === "online";
}

async function refresh(manual = false) {
  if (refreshing) return;
  refreshing = true;
  el("refresh").disabled = true;
  try {
    const ready = await api.ready();
    if (ready.status !== "ok") throw new Error();
    const { items } = await api.objects();
    connection("Сервер доступен", "online");
    el("updated").textContent = "Обновлено в " + new Date().toLocaleTimeString("ru-RU");
    el("error").hidden = true;
    syncCatalog(items);
    await Promise.all([loadSelection(manual), refreshStatuses()]);
  } catch {
    const alive = await api.health().catch(() => null);
    connection(alive ? "Сервер не готов" : "Сервер недоступен", "offline");
    el("error").textContent = "Нет связи с каталогом. Данные могут устареть. Повторим запрос автоматически.";
    el("error").hidden = false;
    if (!catalogSignature) {
      el("trees").textContent = "Каталог недоступен";
      el("intro").textContent = "Ожидание подключения к серверу";
    }
    renderLists();
  } finally {
    refreshing = false;
    el("refresh").disabled = false;
  }
}

el("refresh").onclick = () => refresh(true);
window.addEventListener("online", () => refresh(true));
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
setInterval(() => {
  if (!document.hidden) refresh();
}, 5000);
refresh();
