import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { impact, dependencies, matches } from "./impact/graph.mjs";
import { diagnose } from "./incidents/diagnostics.mjs";
import { criticalAt, validRecord, player } from "./labs/model.mjs";

function walk(edges, id = "c") {
  return impact(dependencies({
    services:["a","b","c","d","e"].map(id=>({id})),
    links:edges.map(([a,b])=>({from_service_id:a,to_service_id:b}))
  }),id);
}

test("Обратный обход цепочки",()=>{
  const result=walk(["ab","bc"]);
  assert.deepEqual(result.path("a"),["a","b","c"]);
  assert.ok(result.direct("b"));
  assert.equal(result.direct("a"),false);
  assert.deepEqual(walk(["ab","bc"],"a").affected,[]);
});
test("Циклы, дубли и петли не возвращают корень",()=>{
  assert.deepEqual(walk(["ab","bc","ca","bc","cc"]).affected,["b","a"]);
});
test("Ромб выбирает кратчайший путь",()=>{
  const result=walk(["ab","bc","ad","dc","ac"]);
  assert.deepEqual(result.path("a"),["a","c"]);
  assert.equal(result.affected.length,3);
});
test("Пустая сеть, неизвестные и отдельные узлы",()=>{
  assert.deepEqual(impact(dependencies({services:[],links:[]}),"a").affected,[]);
  assert.deepEqual(walk(["xc","ab"]).affected,[]);
  assert.deepEqual(walk(["ab"],"z").affected,[]);
});
test("Привязка учитывает хост и тип",()=>{
  const s={id:"app",host_id:"vm"};
  assert.ok(matches(s,{id:"app",parent_id:"vm",kind:"container"}));
  assert.ok(!matches(s,{id:"app",parent_id:"other",kind:"container"}));
  assert.ok(!matches(s,{id:"app",parent_id:"vm",kind:"vm"}));
});
test("Правило опирается на статус API и известный CPU",()=>{
  for (const cpu_pct of [0,84.99,85,85.01]) {
    const status=cpu_pct>=85?"high_cpu":"ok";
    assert.equal(diagnose({status,sample:{cpu_pct}})[0].includes("порог"),cpu_pct>=85);
  }
  assert.match(diagnose({status:"high_cpu",sample:{cpu_pct:null}})[0],/Недостаточно/);
});
test("Отсутствие точки, пустой замер и устаревшие данные различаются",()=>{
  const reason=sample=>diagnose({status:"no_data",sample})[0];
  assert.match(reason(null),/ещё нет/);
  assert.match(reason({cpu_pct:null,memory_used_bytes:null}),/показателей/);
  assert.match(reason({cpu_pct:0}),/свежих/);
});
test("Недоступность API не означает остановку",()=>{
  assert.match(diagnose({status:"stopped"})[0],/остановлен/);
  assert.match(diagnose({status:"stopped"},true)[0],/неизвестен/);
});
test("Граница свежести и восстановление",()=>{
  assert.deepEqual([0,10,20,30,40,41,50].map(t=>criticalAt(t).status),
    ["ok","high_cpu","stopped","stopped","stopped","no_data","ok"]);
  assert.equal(criticalAt(40).cpu,null);
  assert.ok(criticalAt(41).open);
  assert.ok(!criticalAt(50).open);
  assert.equal(criticalAt(50).ram,84);
});
test("Плеер останавливается, перематывается и начинает заново",()=>{
  let state;
  const p=player(4,(i,on)=>{state=[i,on];});
  p.play();assert.deepEqual(state,[0,true]);
  p.pause();assert.deepEqual(state,[0,false]);
  p.seek(12);assert.deepEqual(state,[4,false]);
  p.play();assert.deepEqual(state,[0,true]);
  p.step(-2);assert.deepEqual(state,[0,false]);
});
test("Нельзя воспроизвести испорченную запись",()=>{
  const record=JSON.parse(readFileSync(new URL("./labs/data/queue-results.json",import.meta.url)));
  assert.ok(validRecord(record));
  assert.ok(!validRecord({}));
  record.agent.frames[2].waiting=0;
  assert.ok(!validRecord(record));
});
