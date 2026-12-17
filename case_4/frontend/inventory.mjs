import { icon } from "./icons.mjs";

export const kinds = {
  datacenter: "ЦОД",
  rack: "Стойка",
  server: "Физический сервер",
  vm: "Виртуальная машина",
  container: "Docker-контейнер",
};

const labels = {
  ok: "В норме",
  stopped: "Остановлен",
  high_cpu: "Высокая загрузка CPU",
  no_data: "Нет данных",
};

export function measurable(item) {
  return item.kind === "vm" || item.kind === "container";
}

export function kindLabel(item) {
  if (item.kind === "container" && item.source_id === "sim") return "Симуляция";
  return kinds[item.kind];
}

export function statusLabel(latest) {
  if (latest?.status === "no_data" && latest.sample?.runtime_state === "running"
      && latest.sample.cpu_pct == null && latest.sample.memory_used_bytes == null) return "Нет показателей";
  if (latest?.status === "no_data" && latest.sample) return "Нет свежих данных";
  return labels[latest?.status] ?? "Состояние неизвестно";
}

export function badge(latest) {
  const span = document.createElement("span");
  span.className = "badge " + (latest?.status ?? "");
  span.append(icon(latest?.status ?? "no_data"), statusLabel(latest));
  return span;
}

export function buildTree(items) {
  const treeById = new Map();
  const roots = [];
  for (const item of items) {
    treeById.set(item.id, { ...item, children: [] });
  }
  for (const item of treeById.values()) {
    const parent = treeById.get(item.parent_id);
    if (parent) parent.children.push(item);
    else roots.push(item);
  }
  return { treeById, roots };
}

const container = document.getElementById("trees");
const search = document.getElementById("search");
const fold = document.getElementById("fold");
const rows = new Map();

function setExpanded(row, expanded) {
  row.toggle.setAttribute("aria-expanded", String(expanded));
  row.group.hidden = !expanded;
  const action = expanded ? "Свернуть " : "Раскрыть ";
  row.toggle.setAttribute("aria-label", action + row.item.name);
}

function updateFold() {
  const open = Array.from(rows.values()).some(row => row.group && !row.group.hidden);
  fold.title = open ? "Свернуть всё" : "Раскрыть всё";
  fold.setAttribute("aria-label", fold.title);
  fold.replaceChildren(icon(open ? "fold" : "expand"));
  fold.disabled = Boolean(search.value.trim());
}

fold.onclick = () => {
  const open = Array.from(rows.values()).some(row => row.group && !row.group.hidden);
  for (const row of rows.values()) {
    if (row.group) setExpanded(row, !open);
  }
  updateFold();
};

function renderItem(item, collapsed, onSelect) {
  const li = document.createElement("li");
  const line = document.createElement("div");
  line.className = "tree-line " + item.kind;
  const button = document.createElement("button");
  button.className = "pick";
  button.dataset.id = item.id;
  button.title = item.name + " · " + item.id;
  const name = document.createElement("span");
  name.textContent = item.name;
  button.append(icon(item.kind), name);
  button.onclick = () => onSelect(item.id);
  const row = { li, button, item };
  rows.set(item.id, row);
  li.append(line);
  if (item.children.length) {
    row.toggle = document.createElement("button");
    row.toggle.className = "toggle";
    row.toggle.append(icon("right"));
    row.group = document.createElement("ul");
    for (const child of item.children) row.group.append(renderItem(child, collapsed, onSelect));
    row.toggle.onclick = () => {
      setExpanded(row, row.group.hidden);
      updateFold();
    };
    setExpanded(row, !collapsed.has(item.id));
    line.append(row.toggle);
    li.append(row.group);
  }
  line.append(button);
  if (measurable(item)) {
    row.dot = document.createElement("span");
    button.append(row.dot);
  }
  return li;
}

const noMatches = document.createElement("p");
noMatches.textContent = "Ничего не найдено";
let beforeSearch;

function collapsedIds() {
  const ids = new Set();
  for (const row of rows.values()) {
    if (row.group?.hidden) ids.add(row.item.id);
  }
  return ids;
}

function filter() {
  const query = search.value.trim().toLowerCase();
  if (query) beforeSearch ??= collapsedIds();
  let found = false;
  // Дочерние строки проверяются раньше родителей.
  for (const row of Array.from(rows.values()).reverse()) {
    const item = row.item;
    const match = item.name.toLowerCase().includes(query) || item.id.includes(query);
    const childMatch = item.children.some(child => !rows.get(child.id).li.hidden);
    row.li.hidden = !match && !childMatch;
    if (match) found = true;
    if (row.group && beforeSearch) {
      setExpanded(row, Boolean(query) || !beforeSearch.has(item.id));
    }
  }
  if (!query) beforeSearch = undefined;
  noMatches.hidden = found || !rows.size;
  updateFold();
}

search.oninput = filter;

export function renderTree(roots, onSelect) {
  const collapsed = collapsedIds();
  rows.clear();
  const ul = document.createElement("ul");
  for (const root of roots) ul.append(renderItem(root, collapsed, onSelect));
  container.replaceChildren(ul, noMatches);
  if (!roots.length) container.textContent = "Каталог пуст";
  filter();
}

export function highlight(id, reveal = false) {
  if (reveal) {
    search.value = "";
    filter();
  }
  for (const row of rows.values()) {
    row.button.setAttribute("aria-pressed", String(row.item.id === id));
  }
  if (!reveal) return;
  const row = rows.get(id);
  let parent = rows.get(row.item.parent_id);
  while (parent) {
    setExpanded(parent, true);
    parent = rows.get(parent.item.parent_id);
  }
  row.button.scrollIntoView({ block: "nearest" });
  updateFold();
}

export function updateDots(latestById) {
  for (const { dot, item } of rows.values()) {
    if (!dot) continue;
    const latest = latestById.get(item.id);
    dot.className = "dot " + (latest?.status ?? "");
    dot.title = statusLabel(latest);
    dot.setAttribute("aria-label", dot.title);
    dot.setAttribute("role", "img");
  }
}

export function objectLink(item, latest, onSelect) {
  const button = document.createElement("button");
  button.className = "object-link";
  button.onclick = () => onSelect(item.id, true);
  const title = document.createElement("span");
  const description = document.createElement("small");
  description.textContent = kindLabel(item) + " · " + item.id;
  title.append(item.name, description);
  button.append(icon(item.kind), title);
  if (measurable(item)) button.append(badge(latest));
  button.append(icon("right"));
  return button;
}
