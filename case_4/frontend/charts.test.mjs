import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { cpuText, extractSeries, formatBytes } from "./charts.mjs";

const source = new URL("../contracts/v1/examples/responses.json", import.meta.url);
const examples = JSON.parse(await readFile(source, "utf8"));
const { items } = examples.history;
const interval = examples.ok.interval_seconds;

test("Нули отличаются от отсутствующих показаний", () => {
  assert.equal(cpuText(0), "0 %");
  assert.equal(formatBytes(0), "0 Б");
  assert.equal(cpuText(null), "—");
  assert.equal(formatBytes(null), "—");
  assert.equal(formatBytes(examples.ok.sample.memory_used_bytes), "2 МиБ");
});

test("Пропуск CPU не прерывает ряд памяти", () => {
  const cpu = extractSeries(items, "cpu_pct", interval);
  const memory = extractSeries(items, "memory_used_bytes", interval);
  assert.deepEqual(cpu.map(point => point.y), [0, null, 22]);
  assert.deepEqual(memory.map(point => point.y), items.map(item => item.memory_used_bytes));
});

test("Пропущенный интервал разрывает линию без подстановки замера", () => {
  const series = extractSeries([items[0], items[2]], "cpu_pct", interval);
  assert.equal(series.length, 3);
  assert.equal(series[1].y, null);
  assert.ok(series[0].x < series[1].x && series[1].x < series[2].x);
});

test("Остановленный контейнер и пустое окно не дают нулевых показаний", () => {
  for (const field of ["cpu_pct", "memory_used_bytes"]) {
    assert.equal(extractSeries([examples.stopped.sample], field, interval)[0].y, null);
    assert.deepEqual(extractSeries([], field, interval), []);
  }
});
