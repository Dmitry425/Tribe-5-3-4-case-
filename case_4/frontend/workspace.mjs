import { byId as $, escapeText as esc, download } from "./shared.mjs";
import { dependencies, impact, matches, example } from "./impact/graph.mjs";
import { createMap, levels } from "./impact/impact-map.mjs";
import { diagnose } from "./incidents/diagnostics.mjs";
import { createLabs } from "./labs/labs.mjs";
import { topologyUrl } from "./config.mjs";
import { statusLabel, measurable } from "./inventory.mjs";
import { cpuText, formatBytes } from "./charts.mjs";

const date = value => value ? new Date(value).toLocaleString("ru-RU") : "—";

export function createWorkspace(ctx) {
  let screen, network, pending, error="", teaching=false, note, focus;
  const dialog=$("incident");
  const map=createMap(ctx,open,source);
  const labs=createLabs(ctx);
  $("docs").href=topologyUrl;

  async function loadNetwork(force=false) {
    if (pending) return pending;
    if (network && !force) return;
    error="Загрузка топологии…";
    pending=ctx.api.topology().then(data=>{
      if (data?.schema_version!=="1.0" || ![data.hosts,data.services,data.links].every(Array.isArray))
        throw new Error();
      network=data;
      error=data.hosts.length?"":"В API пока нет хостов. Доступен учебный пример.";
    }).catch(()=>{
      network=null;
      error="Топология недоступна. Повторите запрос или выберите учебный пример.";
    }).finally(()=>{pending=null;});
    return pending;
  }
  async function source(demo, force=true) {
    teaching=demo;
    if (!demo) {
      if (!network) map.load(null,false,"Загрузка топологии…");
      await loadNetwork(force);
      if (teaching) return;
    }
    map.load(demo?example:network,demo,demo?"":error, demo?"db":focus||ctx.selected());
    if (focus && !demo) map.focus(focus);
    focus=null;
  }
  function show() {
    const titles={monitor:"Мониторинг инфраструктуры",impact:"Карта влияния",labs:"Zunami Labs"};
    screen=Object.hasOwn(titles,location.hash.slice(1)) ? location.hash.slice(1) : "monitor";
    if (dialog.open) dialog.close();
    for (const id of Object.keys(titles)) {
      $(id).hidden=id!==screen;
      const link=document.querySelector('nav a[href="#'+id+'"]');
      if (screen===id) link.setAttribute("aria-current","page");
      else link.removeAttribute("aria-current");
    }
    document.querySelector("h1").textContent=titles[screen];
    document.querySelector(".actions").hidden=screen!=="monitor";
    document.title=titles[screen]+ " · ZUNAMI";
    if (screen==="impact") source(false,false);
    labs.visible(screen==="labs");
    window.scrollTo(0,0);
  }
  window.addEventListener("hashchange",show);
  function open(id) {
    const item=ctx.catalog().get(id);
    if (!item || !measurable(item)) return;
    if ($("issues").matches(":popover-open")) $("issues").hidePopover();
    if (ctx.selected()!==id) ctx.select(id);
    // Переносим действующие графики, чтобы не создавать ещё один запрос истории.
    $("history-slot").append($("metrics"));
    dialog.showModal();
    dialog.scrollTop=0;
    loadNetwork().then(details);
    details();
  }
  function details() {
    if (!dialog.open) return;
    const id=ctx.selected(), item=ctx.catalog().get(id);
    if (!item || !measurable(item)) return dialog.close();
    const latest=ctx.latestById.get(id), sample=latest?.sample;
    const [fact,tip]=diagnose(latest,!ctx.online());
    const service=network?.services.find(s=>matches(s,item));
    const graph=service && impact(dependencies(network),id);
    const consumers=graph ? graph.affected.map(key=>key+(graph.direct(key)?" (прямая)":" (косвенная)")).join(", ") || "Нет по данным топологии" :
      error || "Связи сервиса не определены";
    const info=[
      ["Статус",ctx.online() && latest?statusLabel(latest):"Нет ответа · проверьте соединение"],
      ["Источник",item.source_id==="sim"?"sim · симулятор":item.source_id??"—"],
      ["Последний замер",date(sample?.observed_at)],
      ["Интервал",latest?latest.interval_seconds+" с":"—"],
      ["CPU / RAM",cpuText(sample?.cpu_pct)+" / "+formatBytes(sample?.memory_used_bytes)],
      ["Критичность",levels[service?.criticality]??"Нет данных"],
      ["Успешное чтение",date(ctx.checked.get(id))],
      ["Возможное влияние",consumers]
    ];
    $("findings").innerHTML=`<h2>${esc(item.name)}</h2><small>${esc(id)}</small>
      <dl>${info.map(([k,v])=>`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
      <div class="explain"><b>${esc(fact)}</b><p>Что проверить · ${esc(tip)}</p>
      <small>Первопричина и время начала по последнему замеру не определяются.</small></div>`;
    $("locate").disabled=!service;
    note=[item.name,id,...info.map(row=>row.join(" — ")),fact,"Рекомендация — "+tip,
      "Влияние рассчитано по связям. Первопричина и время начала неизвестны."].join("\n");
  }
  $("save-note").onclick=()=>download("ZUNAMI-incident.txt",note+"\nОтчёт сформирован "+date(Date.now()));
  $("dismiss").onclick=()=>dialog.close();
  dialog.onclose=()=>document.querySelector(".details").append($("metrics"));
  $("diagnose").onclick=()=>open(ctx.selected());
  $("locate").onclick=()=>{
    focus=ctx.selected();
    dialog.close();
    if (screen==="impact") source(false,false);
    else location.hash="impact";
  };
  show();
  return {open,theme:labs.theme,update() {
    if (screen==="impact") map.update();
    if (screen==="labs") labs.update();
    details();
  }};
}
