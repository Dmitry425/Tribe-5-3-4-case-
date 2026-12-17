import { escapeText as esc, byId as $ } from "../shared.mjs";
import { dependencies, impact, matches } from "./graph.mjs";
import { statusLabel } from "../inventory.mjs";

export const levels = {low:"Низкая",medium:"Средняя",high:"Высокая",critical:"Критическая"};
const short = (s,max=22) => esc(s.length>max ? s.slice(0,max-1)+"…" : s);

// Карта использует координаты SVG. Перемещаем окно просмотра, не сами данные.
export function createMap(ctx, open, onSource) {
  $("impact").innerHTML = `
    <div class="row toolbar">
      <b class="flag" id="origin"></b><span id="net-count"></span>
      <button class="btn" id="use-real">Обновить топологию</button>
      <button class="btn" id="use-demo">Учебный пример</button>
    </div>
    <div class="split">
      <div class="panel board">
        <div class="row"><b>Сервисы и связи</b><div class="row tools">
          <button id="minus" aria-label="Уменьшить">−</button><button id="fit">Вся карта</button>
          <button id="plus" aria-label="Увеличить">+</button><button id="center">К узлу</button>
        </div></div>
        <div id="scene"><svg id="net" aria-label="Сеть сервисов"></svg><p id="blank"></p></div>
        <div class="row legend"><span>→ Запрос</span><span class="ok">Норма</span>
          <span class="high_cpu">Влияние / CPU</span><span class="stopped">Отказ / остановка</span>
          <span class="no_data">Нет данных</span></div>
      </div>
      <div class="panel inspector">
        <div class="eyebrow" id="mode"></div><div id="selection"></div>
        <div class="row"><button id="simulate" class="btn primary">Смоделировать отказ</button>
        <button id="inspect" class="btn">Диагностика</button></div>
        <div id="paths"></div>
      </div>
    </div>`;
  let topology, demo, choice, failed, index, walk, positions, box, extent, drag;
  const svg = $("net");
  $("use-real").onclick = () => onSource(false);
  $("use-demo").onclick = () => onSource(true);
  function viewport() { svg.setAttribute("viewBox",box.join(" ")); }
  function fit() { box = [...extent]; viewport(); }
  function zoom(k) {
    if (!box || box[2]*k < 160 || box[2]*k > extent[2]*3) return;
    box = [box[0]+box[2]*(1-k)/2, box[1]+box[3]*(1-k)/2, box[2]*k, box[3]*k];
    viewport();
  }
  function center() {
    const pos = positions?.get(choice);
    if (!pos) return;
    box = [pos.x-230,pos.y-180,460,360];
    viewport();
  }
  $("center").onclick=center;
  $("plus").onclick=()=>zoom(.8);
  $("minus").onclick=()=>zoom(1.25);
  $("fit").onclick=()=>{ if (extent) fit(); };
  svg.onpointerdown = e => {
    if (!box || e.target.closest("[data-node]")) return;
    drag = [e.clientX,e.clientY,...box];
    svg.setPointerCapture(e.pointerId);
  };
  svg.onpointermove = e => {
    if (!drag) return;
    const k=1/svg.getScreenCTM().a;
    box[0]=drag[2]+(drag[0]-e.clientX)*k;
    box[1]=drag[3]+(drag[1]-e.clientY)*k;
    viewport();
  };
  svg.onlostpointercapture=()=>{drag=null;};
  function choose(id) {
    choice=id;
    failed=false;
    walk=impact(index,choice);
    update();
  }
  $("simulate").onclick=()=>{failed=!failed;update();};
  $("inspect").onclick=()=>open(choice);
  function load(data, teaching, message, focus) {
    topology=data;
    demo=teaching;
    $("origin").textContent=demo?"Учебный пример":"Топология API";
    $("net-count").textContent=data ? "Хосты · "+data.hosts.length+"　 Сервисы · "+data.services.length+"　 Связи · "+data.links.length : "";
    $("use-demo").disabled=!!demo;
    $("use-real").textContent=demo?"К данным API":"Обновить топологию";
    $("blank").textContent=message;
    $("blank").hidden=!message;
    svg.replaceChildren();
    positions=new Map();
    $("selection").textContent=data?.services.length?"Выберите сервис для анализа.":"Нет сервисов для анализа.";
    $("paths").replaceChildren();
    delete $("paths").dataset.key;
    $("mode").textContent="Анализ зависимостей";
    $("inspect").hidden=false;
    $("inspect").disabled=$("simulate").disabled=true;
    if (!data) { box=null; extent=null; return; }
    index=dependencies(data);
    const groups = new Map(data.hosts.map(h=>[h.id,[]]));
    for (const service of data.services) groups.get(service.host_id)?.push(service);
    const height=160+Array.from(groups.values()).reduce((max,g)=>Math.max(max,g.length),1)*124;
    extent=[0,0,Math.max(1,groups.size)*348,height];
    const nodes=[];
    data.hosts.forEach((host,i)=>{
      const x=174+i*348;
      const services=groups.get(host.id);
      nodes.push(`<rect class="zone" x="${x-126}" y="22" width="252" height="${height-44}" rx="16"/>
        <text class="host" x="${x}" y="54">${short(host.name,25)}</text>
        <text class="hint" data-host="${esc(host.id)}" x="${x}" y="77"></text>`);
      services.forEach((s,j)=>{
        const y=154+j*124;
        positions.set(s.id,{x,y});
        nodes.push(`<g transform="translate(${x},${y})" tabindex="0" role="button" data-node="${esc(s.id)}">
          <title>${esc(s.name)} · ${esc(s.id)}</title><rect x="-106" y="-45" width="212" height="90" rx="12"/>
          <text y="-17">${short(s.name)}</text><text class="hint" y="4">${short(s.id,27)}</text>
          <text class="live" y="27"></text></g>`);
      });
    });
    const edges=[];
    for (const [i,l] of data.links.entries()) {
      const a=positions.get(l.from_service_id), b=positions.get(l.to_service_id);
      if (!a || !b) continue;
      const same=a.x===b.x, sign=a.x<b.x?1:-1;
      const x=a.x+sign*106, end=same?x:b.x-sign*106;
      const mid=same?x-55:(x+end)/2;
      const d=a===b ? `M${x},${a.y-15} c-50,-55 -50,55 0,30` :
        `M${x},${a.y} C${mid},${a.y} ${mid},${b.y} ${end},${b.y}`;
      edges.push(`<g data-edge="${i}"><path d="${d}" marker-end="url(#arrow)"/>
        <text x="${same?x-27:mid}" y="${(a.y+b.y)/2-8}">${esc(l.protocol)}:${esc(l.port)}</text></g>`);
    }
    svg.innerHTML=`<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path fill="var(--violet)" d="M0 0L6 3L0 6Z"/></marker></defs>`+nodes.join("")+edges.join("");
    for (const g of svg.querySelectorAll("[data-node]")) {
      g.onclick=()=>choose(g.dataset.node);
      g.onkeydown=e=>{if (["Enter"," "].includes(e.key)) {e.preventDefault();g.onclick();}};
    }
    fit();
    choose(positions.has(focus)?focus:data.services[0]?.id);
  }

  function state(item) {
    if (demo) return "Учебный узел";
    if (!item) return "Нет привязки";
    const latest=ctx.latestById.get(item.id);
    return ctx.online() && latest ? statusLabel(latest) : "Нет ответа";
  }
  function update() {
    if (!topology) return;
    const catalog=ctx.catalog();
    for (const t of svg.querySelectorAll("[data-host]")) {
      const item=catalog.get(t.dataset.host);
      const label=state(item?.kind==="vm"?item:null);
      t.textContent=(demo?"":t.dataset.host.slice(0,12)+" · ")+label;
    }
    if (!choice) return;
    const services=new Map(topology.services.map(s=>[s.id,s]));
    for (const g of svg.querySelectorAll("[data-node]")) {
      const id=g.dataset.node, item=catalog.get(id);
      const bound=!demo && matches(services.get(id),item);
      const tag=failed && id===choice?"Отказ в модели":failed && walk.contains(id)?"Риск в модели":"";
      g.classList.toggle("risk",tag==="Риск в модели");
      g.classList.toggle("out",tag==="Отказ в модели");
      g.setAttribute("aria-pressed",id===choice);
      const text=g.querySelector(".live");
      text.textContent=tag || state(bound?item:null);
      g.querySelector("title").textContent=services.get(id).name+" · "+state(bound?item:null);
      text.setAttribute("class","live "+(bound && ctx.online()?ctx.latestById.get(id)?.status:""));
    }
    for (const g of svg.querySelectorAll("[data-edge]")) {
      const l=topology.links[g.dataset.edge];
      g.classList.toggle("hot", failed && walk.via(l.from_service_id)===l.to_service_id);
    }
    const s=services.get(choice), item=catalog.get(choice);
    const bound=!demo && matches(s,item);
    const last=bound && ctx.latestById.get(choice)?.sample;
    $("mode").textContent=failed?"Моделирование · условный отказ":demo?"Учебная топология":"Выбранный сервис";
    $("selection").innerHTML=`<h2>${esc(s.name)}</h2><small>${esc(choice)} · ${esc(s.host_id)}</small>
      <p>Критичность · ${levels[s.criticality]??"—"}</p>
      <p>${demo?"Учебный узел": "API · "+state(bound?item:null)}${bound && item.source_id==="sim"?" · симулятор":""}</p>
      ${last?"<small>Замер "+new Date(last.observed_at).toLocaleString("ru-RU")+"</small>":""}
      ${bound && ctx.checked.has(choice)?"<small>Проверено "+new Date(ctx.checked.get(choice)).toLocaleTimeString("ru-RU")+"</small>":""}`;
    $("simulate").disabled=false;
    $("simulate").textContent=failed?"Сбросить сценарий":"Смоделировать отказ";
    $("inspect").hidden=demo;
    $("inspect").disabled=!bound;
    if ($("paths").dataset.key === choice) return;
    $("paths").dataset.key=choice;
    $("paths").innerHTML=`<h3>Возможное влияние · ${walk.affected.length}</h3>
      ${walk.affected.slice(0,100).map(id=>`<p><b>${esc(services.get(id).name)}</b> · ${walk.direct(id)?"Прямая":"Косвенная"}
      <small>${levels[services.get(id).criticality]??"—"} · ${walk.path(id).map(esc).join(" → ")}</small></p>`).join("") || "<p>Зависимых сервисов в графе нет.</p>"}
      ${walk.affected.length>100?"<p>Показаны первые 100 цепочек.</p>":""}<small>Стрелка идёт от клиента к сервису. Связь указывает на риск, фактический отказ нужно проверять отдельно.</small>`;
  }
  return { load,update,focus(id) { if (positions?.has(id)) {choose(id);center();} } };
}
