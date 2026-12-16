import { monitorApi } from "./api.mjs";
import { apiBase } from "./config.mjs";

const api = monitorApi(apiBase);
const nav = document.querySelector(".navigation");
const monitorLink = document.createElement("a");
monitorLink.href = "/";
monitorLink.textContent = "Мониторинг";
nav.querySelector('a[href="#home"]').textContent = "Сетевая топология";
nav.prepend(monitorLink);
nav.style.flexWrap = "wrap";

const files = document.getElementById("file-list");
const example = document.getElementById("get-example");
const load = document.createElement("button");
load.type = "button";
load.className = "text-button";
load.textContent = "Загрузить из мониторинга";
const actions = document.createElement("div");
actions.style.cssText = "display:flex;flex-wrap:wrap;justify-content:space-between;column-gap:16px";
example.before(actions);
actions.append(load, example);
// Кейс №3 объединяет файлы. Показываем импорт только при пустой очереди.
const queue = new MutationObserver(() => {
  load.hidden = files.childElementCount > 0;
  if (load.hidden) notice.hidden = true;
});
queue.observe(files, { childList: true });
const notice = document.createElement("p");
notice.setAttribute("role", "alert");
notice.className = "upload-status";
notice.hidden = true;
actions.after(notice);

async function importTopology() {
  load.disabled = true;
  load.textContent = "Загрузка топологии…";
  notice.hidden = true;
  const input = document.getElementById("files");
  try {
    const file = await api.topologyFile();
    if (files.childElementCount) return;
    // Штатный обработчик кейса №3 сам проверяет файл и строит предпросмотр.
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  } catch (error) {
    if (files.childElementCount) return;
    notice.textContent = error.message + " Схема из мониторинга не загружена.";
    notice.hidden = false;
  } finally {
    load.disabled = false;
    load.textContent = "Загрузить из мониторинга";
  }
}

load.onclick = importTopology;
if (new URLSearchParams(location.search).get("source") === "monitor") {
  window.history.replaceState(null, "", location.pathname + location.hash);
  importTopology();
}
