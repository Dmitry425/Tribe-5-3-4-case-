const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const time = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const units = ["Б", "КиБ", "МиБ", "ГиБ", "ТиБ", "ПиБ"];

export function formatBytes(bytes) {
  if (bytes == null) return "—";
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  return number.format(value) + " " + units[unit];
}

export function cpuText(value) {
  return value == null ? "—" : number.format(value) + " %";
}

export function extractSeries(points, field, interval) {
  const values = [];
  let previous;
  for (const point of points) {
    const x = Date.parse(point.observed_at);
    // Переносим разрыв на график, не интерполируя пропущенные измерения.
    if (previous != null && x - previous > interval * 1500) {
      values.push({ x: (previous + x) / 2, y: null });
    }
    values.push({ x, y: point[field] });
    previous = x;
  }
  return values;
}

const plots = [
  { id: "cpu", field: "cpu_pct", format: cpuText },
  { id: "ram", field: "memory_used_bytes", format: formatBytes },
];

function createChart(plot, canvas) {
  return new Chart(canvas, {
    type: "line",
    data: {
      datasets: [{
        data: [],
        borderWidth: 2,
        fill: true,
        spanGaps: false,
        pointHoverRadius: 5,
        pointRadius(context) {
          const points = context.dataset.data;
          const i = context.dataIndex;
          if (points[i - 1]?.y == null && points[i + 1]?.y == null) return 3;
          return points.length > 80 ? 0 : 2;
        },
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      parsing: false,
      interaction: { intersect: false, mode: "nearest", axis: "x" },
      scales: {
        x: {
          type: "linear",
          ticks: { callback: value => time.format(value), maxRotation: 0 },
        },
        y: {
          beginAtZero: true,
          max: plot.id === "cpu" ? 100 : undefined,
          ticks: { callback: plot.format, maxTicksLimit: 5, precision: 0 },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          displayColors: false,
          callbacks: {
            title: entries => new Date(entries[0].parsed.x).toLocaleString("ru-RU"),
            label: entry => plot.format(entry.parsed.y),
          },
        },
      },
    },
  });
}

export function updateCharts({ points, start, end, message }, interval) {
  const css = getComputedStyle(document.documentElement);
  Chart.defaults.font.family = css.fontFamily;
  for (const plot of plots) {
    const canvas = document.getElementById(plot.id + "-chart");
    plot.chart ??= createChart(plot, canvas);
    const chart = plot.chart;
    const series = extractSeries(points, plot.field, interval);
    const hasData = series.some(point => point.y != null);
    const empty = canvas.nextElementSibling;
    empty.hidden = hasData;
    empty.textContent = message || "За этот период нет измерений";
    const color = css.getPropertyValue("--" + plot.id).trim();
    const dataset = chart.data.datasets[0];
    dataset.borderColor = color;
    dataset.backgroundColor = color + "18";
    dataset.data = series;

    const { x, y } = chart.options.scales;
    x.min = start;
    x.max = end;
    x.ticks.count = canvas.parentElement.clientWidth < 350 ? 3 : 4;
    x.ticks.autoSkip = false;
    // Без значений памяти оставляем сетку без выдуманной шкалы в байтах.
    y.ticks.precision = hasData ? 0 : undefined;
    y.ticks.callback = hasData || plot.id === "cpu" ? plot.format : () => "";
    y.ticks.count = !hasData || plot.id === "cpu" ? 5 : undefined;
    y.ticks.autoSkip = hasData && plot.id === "ram";
    for (const axis of [x, y]) {
      axis.ticks.color = css.getPropertyValue("--muted");
      axis.ticks.font = { size: 11 };
      axis.grid.color = css.getPropertyValue("--grid");
      axis.grid.drawTicks = false;
      axis.border.display = false;
      axis.ticks.padding = 7;
    }
    chart.update("none");
  }
}
