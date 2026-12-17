import { byId as $, escapeText as esc, download } from "../shared.mjs";
import { cpuText, formatBytes } from "../charts.mjs";
import { statusLabel } from "../inventory.mjs";
import { player, criticalAt, validRecord } from "./model.mjs";

const number = n => n.toLocaleString("ru-RU",{maximumFractionDigits:2});
const phases=["Норма","Перегрузка","Остановка","Нет замеров","Устаревание","Возврат"];
const explanations=[
  "Виртуальная машина и контейнер передали первый замер.",
  "Порог 85% превышен у двух объектов. Для каждого открывается собственный инцидент.",
  "Контейнер остановлен. У него нет показаний CPU и памяти. ВМ продолжает работать.",
  "Новых замеров нет. До 40-й секунды включительно API сохраняет статус остановки.",
  "После последнего замера прошло больше двух интервалов. Подтверждения восстановления нет.",
  "Новые значения ниже порога. Сценарий имитирует восстановление, автоматический ремонт не выполняется."
];
const labels=["Сбой","Накопление","Открытие БД","Повтор","Завершение"];
const recorded={
  agent:["Приёмник сохранил пакет A, но агент не получил ответ. Пакет остаётся в SQLite.",
    "Добавился пакет B. Он ждёт за пакетом A.",
    "Очередь заново открыта из того же файла. A остался первым, тело и UUID сохранены.",
    "Приёмник узнал пакет A и вернул duplicate. Агент удалил подтверждённую запись.",
    "На пакет B получен accepted. Обе записи подтверждены, очередь пуста."],
  worker:["CPU вырос до 95%. При отправке уведомления тест вернул HTTP 503.",
    "CPU снизился до 18%. Уведомление о восстановлении ждёт за сообщением об аварии.",
    "Хранилище закрыли и открыли заново. Два уведомления и курсор сохранились.",
    "Тестовые часы продвинулись на две секунды. Повтор первого сообщения успешен.",
    "Второе сообщение принято тестовым получателем. Обе строки остались со статусом sent."]
};

function stats(items) {
  return items.map(([name,value])=>`<div><small>${name}</small><strong>${esc(value)}</strong></div>`).join("");
}

export function createLabs(ctx) {
  $("labs").innerHTML=`<div class="row tabs">
    <button data-lab="queue">Очереди SQLite</button><button data-lab="critical">Critical Lab</button>
    <button data-lab="benchmark">Нагрузка</button></div><div id="lab-body"></div>`;
  let current="queue", queue="agent", run, chart, watching=false, generation=0, shown=false;
  const body=$("lab-body");
  function theme() {
    if (!chart) return;
    const css=getComputedStyle(document.documentElement);
    for (const axis of Object.values(chart.options.scales)) {
      axis.ticks.color=css.getPropertyValue("--muted");
      axis.grid.color=css.getPropertyValue("--grid");
    }
    chart.update("none");
  }
  function plot(ticks,series,max) {
    chart=new Chart($("lab-chart"),{
      type:"line",data:{labels:ticks,datasets:series.map(([label,values],i)=>({
        label,data:values,borderColor:i?"#318eae":"#ac58c9",backgroundColor:i?"#318eae":"#ac58c9",
        fill:false,spanGaps:false,borderWidth:3,pointRadius:4
      }))},
      options:{responsive:true,maintainAspectRatio:false,animation:false,
        plugins:{legend:{display:false}},scales:{x:{ticks:{maxRotation:0}},
        y:{beginAtZero:true,suggestedMax:max,ticks:{precision:0,maxTicksLimit:5}}}}
    });
    theme();
  }
  function controls(names,times,render) {
    const end=times.at(-1);
    $("controls").innerHTML=`<div class="row">
      <button class="btn primary" id="play"></button><button id="restart" class="btn">Сначала</button>
      <button id="prev" class="btn" aria-label="Предыдущий шаг">←</button>
      <button id="next" class="btn" aria-label="Следующий шаг">→</button>
      <select aria-label="Скорость" id="speed"><option value="1">1×</option><option value="2">2×</option><option value="5">5×</option></select>
      <b id="counter"></b></div>
      <input id="seek" type="range" min="0" max="${end}" value="0" aria-label="Позиция">
      <div class="row tabs" id="steps">${names.map(n=>"<button>"+n+"</button>").join("")}</div>`;
    run=player(end,(i,playing)=>{
      const step=times.filter(t=>t<=i).length-1;
      $("play").textContent=playing?"Пауза":i===end?"Повторить":"Воспроизвести";
      $("seek").value=i;
      $("counter").textContent=end===50?i+" / 50 с":"Шаг "+(i+1)+" из 5";
      $("prev").disabled=!i;
      $("next").disabled=i===end;
      [...$("steps").children].forEach((el,j)=>el.setAttribute("aria-pressed",j===step));
      render(i);
    });
    [...$("steps").children].forEach((el,i)=>el.onclick=()=>run.seek(times[i]));
    $("play").onclick=run.play;
    $("restart").onclick=()=>run.seek(0);
    $("prev").onclick=()=>run.step(-1);
    $("next").onclick=()=>run.step(1);
    $("seek").oninput=e=>run.seek(+e.target.value);
    $("speed").onchange=e=>run.speed(+e.target.value);
    run.seek(0);
  }

  function scaffold(label,meta,buttons) {
    body.innerHTML=`<div class="row toolbar"><b class="flag">${label}</b><small>${meta}</small>
      <div class="row tabs">${buttons}</div></div>
      <div class="split"><div class="panel">
      <div id="flow"></div><div class="stats" id="stats"></div>
      <div id="axis"></div><div class="lab-plot"><canvas id="lab-chart" role="img" aria-label="График эксперимента"></canvas></div>
      <div id="controls"></div></div><div class="panel inspector">
      <div id="narrative"></div><button id="protocol" class="btn">Скачать протокол</button></div></div>`;
  }
  function renderQueue(data) {
    if (!validRecord(data)) throw Error();
    const agent=queue==="agent", test=data[queue], frames=test.frames;
    scaffold("Запись испытания SQLite","Внешние ответы имитированы · "+data.revision.slice(0,7),
      `<button id="agent" aria-pressed="${agent}">Агент</button><button id="worker" aria-pressed="${!agent}">Telegram Worker</button>`);
    $("agent").onclick=()=>{queue="agent";mount();};
    $("worker").onclick=()=>{queue="worker";mount();};
    $("axis").textContent=agent?"Пакеты в очереди · по шагам":"Ожидающие уведомления · по шагам";
    plot([1,2,3,4,5],[["Ожидают",[]]],2);
    controls(labels,[0,1,2,3,4],i=>{
      const r=frames[i], done=i===frames.length-1;
      const retries=Math.max(0,r.attempts-r.confirmed-(r.waiting && !r.confirmed?1:0));
      $("flow").innerHTML=`<div class="pipeline">
        <b>${agent?"Агент":"Worker"}</b>→<b class="sqlite">SQLite <span>${"▰".repeat(r.waiting)||"–"}</span></b>
        <strong class="${i<3?"blocked":"sent"}">${i<3?"×":"→"}</strong>
        <b>${agent?"API → БД":"Telegram"}</b></div>`;
      $("stats").innerHTML=stats([["Создано",r.created],["Ожидают",r.waiting],
        [agent?"Подтверждено":"Отправлено",r.confirmed],["Попытки",r.attempts]]);
      chart.data.datasets[0].data=frames.slice(0,i+1).map(f=>f.waiting);
      chart.update("none");
      const extra=agent?"Переполнение · при лимите 2 отклонён "+test.overflow+" пакет. Первые два сохранились.":
        "HTTP 429 · пауза "+test.rateLimitSeconds+" с. При HTTP 403 сообщение переходит в "+test.forbidden+".";
      $("narrative").innerHTML=`<div class="eyebrow">${done?"Проверка пройдена":"Шаг 0"+(i+1)}</div>
        <h2>${labels[i]}</h2><p>${recorded[queue][i]}</p>
        <div class="explain">Пик очереди · ${Math.max(...frames.slice(0,i+1).map(f=>f.waiting))}
        <br>Повторные попытки · ${retries}<br>
        ${agent?"Отброшено · "+r.dropped:"Ошибки доставки (failed) · "+r.failed+"<br>Курсор · "+r.cursor}
        ${done?"<br>"+(agent?"FIFO и UUID сохранены":"Порядок уведомлений сохранён"):""}</div>
        <small>Отдельный тест</small><p>${extra}</p>`;
    });
    $("protocol").onclick=()=>download("ZUNAMI-"+queue+".json",JSON.stringify({
      mode:"Запись SQLite, внешние ответы имитированы",revision:data.revision,queue,labels,...test},null,2));
  }
  function critical() {
    scaffold("Учебная симуляция","VM SIM · интервал 10 с",'<button id="watch">Начать наблюдение</button>');
    $("watch").onclick=()=>{watching=true; mount();};
    $("flow").innerHTML="<h2>Остановка и восстановление</h2>";
    $("axis").innerHTML='<b style="color:#ac58c9">● CPU, %</b>　<b style="color:#318eae">● Память, МиБ</b> · контейнер';
    const timeline=[0,10,20,30,40,50];
    plot(timeline.map(n=>n+" с"),[["CPU, %",[]],["Память, МиБ",[]]],260);
    controls(phases,[0,10,20,30,41,50],t=>{
      const r=criticalAt(t);
      $("stats").innerHTML=stats([["CPU ВМ",cpuText(r.vm)],["CPU сервиса",cpuText(r.cpu)],["Память, МиБ",r.ram??"—"]]);
      chart.data.datasets.forEach((s,i)=>s.data=timeline.filter(n=>n<=t).map(n=>criticalAt(n)[i?"ram":"cpu"]));
      chart.update("none");
      $("narrative").innerHTML=`<div class="eyebrow">vm-sim.api · ${t} с</div><h2>${phases[r.phase]}</h2>
        <p>${explanations[r.phase]}</p><b>${statusLabel({...r,sample:true})}</b>
        <div class="explain">Ожидаемая реакция Telegram<br><b>${r.open?"Инцидент открыт":t===50?"Инцидент закрыт":"Нет инцидента"}</b></div>
        <p>Сообщения не отправляются. У самой ВМ отдельный инцидент.</p>`;
    });
    $("protocol").onclick=()=>download("ZUNAMI-critical.txt","Учебная симуляция, интервал 10 с\n"+
      [0,10,20,30,40,41,50].map(t=>t+" с · "+phases[criticalAt(t).phase]+" · "+JSON.stringify(criticalAt(t))).join("\n"));
  }

  function update() {
    if (!$("sim-live")) return;
    $("sim-live").innerHTML=["vm-sim","vm-sim.api"].map(id=>{
      const last=ctx.latestById.get(id), s=last?.sample;
      const state=!ctx.online()?"Сервер недоступен":!ctx.catalog().has(id)?"Объект не найден":statusLabel(last);
      return `<div class="panel"><div class="eyebrow">${id}</div><h2>${state}</h2>
        <div class="stats">${stats([["CPU",cpuText(s?.cpu_pct)],["RAM",formatBytes(s?.memory_used_bytes)]])}</div>
        <small>Последний замер · ${s?new Date(s.observed_at).toLocaleString("ru-RU"):"—"}</small></div>`;
    }).join("");
  }
  function benchmark(rows) {
    const keys=["objects","requests","saved_samples","saved_events","expected_samples","metrics_per_second",
      "p95_ms","p99_ms","errors","overrun_cycles","cycles"];
    if (!Array.isArray(rows) || !rows.length || !rows.every(r=>keys.every(k=>Number.isFinite(r[k])))) throw Error();
    const headings=["Объекты","POST","Точки / план","События","Точек/с","p95, мс","p99, мс","Ошибки","Опоздания","Сверка"];
    body.innerHTML=`<div class="row toolbar"><b class="flag">Запись нагрузочного теста</b>16.12.2026 · Windows · PostgreSQL · пакет 50 · до 8 POST одновременно</div>
      <div class="panel"><h2>Скорость записи метрик</h2>
      ${rows.map(r=>`<div class="bar-row"><b>${number(r.objects)} объектов</b><div><div style="width:${100*r.metrics_per_second/Math.max(...rows.map(v=>v.objects))}%"></div></div><span>${number(r.metrics_per_second)} точек/с</span></div>`).join("")}
      <div class="scroll"><table><thead><tr>${headings.map(h=>"<th>"+h+"</th>").join("")}</tr></thead><tbody>
      ${rows.map(r=>`<tr>${[r.objects,r.requests,r.saved_samples+" / "+r.expected_samples,r.saved_events,
        number(r.metrics_per_second),number(r.p95_ms),number(r.p99_ms),r.errors,r.overrun_cycles+" из "+r.cycles,
        r.saved_samples===r.expected_samples && r.saved_events===r.saved_samples && !r.errors?"Пройдена":"Расхождение"].map(x=>"<td>"+esc(x)+"</td>").join("")}</tr>`).join("")}
      </tbody></table></div><div class="explain">При 3 000 объектах записаны все точки, но каждый из четырёх циклов занял больше секунды. По короткой серии нельзя установить предел системы.</div>
      <p>p95 и p99 показывают время, в которое уложились 95% и 99% запросов. Замер локальный, без агентов и Telegram. Период генератора — 1 с.</p></div>`;
  }
  function stop() {
    generation++;
    run?.pause();
    run=null;
    chart?.destroy();
    chart=null;
  }
  async function mount() {
    stop();
    const ticket=generation;
    for (const b of document.querySelectorAll("[data-lab]")) b.setAttribute("aria-pressed",b.dataset.lab===current);
    if (current==="critical") {
      if (!watching) return critical();
      body.innerHTML=`<div class="row toolbar"><b class="flag">Наблюдение · данные API симулятора</b>
        <button id="back" class="btn">К учебной симуляции</button></div>
        <p>Используется общий опрос мониторинга. Генератор не запускается. Если точки не обновляются, проверьте, работает ли он на VM-A.</p>
        <div id="sim-live" class="split"></div>`;
      $("back").onclick=()=>{watching=false;mount();};
      return update();
    }
    body.textContent="Загружаем запись…";
    try {
      const response=await fetch(new URL("./data/"+current+"-results.json",import.meta.url));
      if (!response.ok) throw Error();
      const data=await response.json();
      if (ticket===generation) (current==="queue"?renderQueue:benchmark)(data);
    } catch {
      if (ticket===generation) body.textContent="Запись отсутствует или повреждена. Проверьте сборку и нажмите вкладку ещё раз.";
    }
  }
  for (const b of document.querySelectorAll("[data-lab]")) b.onclick=()=>{
    current=b.dataset.lab;watching=false;mount();
  };
  document.addEventListener("visibilitychange",()=>{if(document.hidden) run?.pause();});
  return {theme,update,visible(active) {
    if (shown===active) return;
    shown=active;
    if (active) mount(); else stop();
  }};
}
