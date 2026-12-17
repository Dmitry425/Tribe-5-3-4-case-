"""Summarize measured traffic, export raw attempts and compare saved runs."""

import csv
import json
import math
from collections import Counter
from dataclasses import asdict
from html import escape
from pathlib import Path
from statistics import fmean

from .scenario import Scenario
from .traffic import Measurement


def percentile(ordered: list[float], percent: int) -> float:
    """Nearest rank, including an observed value for small sample sizes."""
    return ordered[math.ceil(len(ordered) * percent / 100) - 1]


def summarize(scenario: Scenario, result: Measurement, saved: int, events: int) -> dict:
    attempts = result.attempts
    latencies = sorted(item.latency_ms for item in attempts)
    statuses = Counter(str(item.status) for item in attempts if item.status is not None)
    outcomes = Counter(item.outcome for item in attempts)
    errors = len(attempts) - outcomes["accepted"] - outcomes["duplicate"]
    inserted = sum(item.inserted for item in attempts)
    expected = scenario.objects * scenario.cycles
    history_p95 = None
    if result.history_ms:
        history_p95 = percentile(sorted(result.history_ms), 95)
    return {
        **scenario.model_dump(),
        "synthetic": True,
        "source_interval_s": scenario.source_interval,
        "started_utc": result.started_utc,
        "duration_s": result.duration_s,
        "overrun_cycles": result.overruns,
        "requests": len(attempts),
        "requests_per_second": len(attempts) / result.duration_s,
        "sent_samples": sum(item.samples for item in attempts),
        "expected_samples": expected,
        "acknowledged_samples": inserted,
        "saved_samples": saved,
        "saved_events": events,
        "metrics_per_second": saved / result.duration_s,
        "mean_ms": fmean(latencies),
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "history_p95_ms": history_p95,
        "errors": errors,
        "error_percent": 100 * errors / len(attempts),
        "no_response": len(attempts) - sum(statuses.values()),
        "http_statuses": dict(statuses),
        "outcomes": dict(outcomes),
        "verified": errors == 0 and expected == inserted == saved == events,
    }


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            values = {}
            for key, value in row.items():
                if isinstance(value, dict):
                    value = json.dumps(value, sort_keys=True)
                values[key] = value
            writer.writerow(values)


def chart(rows: list[dict]) -> str:
    """Self-contained SVG, with one zero-based scale per panel."""
    panels = [
        ("metrics_per_second", "Сохранённые точки / с", "#057965"),
        ("requests_per_second", "POST / с", "#126296"),
        ("p50_ms", "p50, мс", "#126296"),
        ("p95_ms", "p95, мс", "#7646a3"),
        ("p99_ms", "p99, мс", "#7646a3"),
        ("error_percent", "Ошибки, %", "#b13d30"),
    ]
    panel_height = 60 + 30 * len(rows)
    height = 88 + 3 * panel_height
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1180" height="{height}" '
        f'viewBox="0 0 1180 {height}" font-family="Arial,sans-serif" fill="#192d43">',
        '<rect width="100%" height="100%" fill="#f3f6fa"/>',
        '<text x="24" y="34" font-size="22" font-weight="bold">'
        'ZUNAMI  /  Синтетическая нагрузка · HTTP → PostgreSQL</text>',
        '<text x="24" y="60" font-size="14">№ строки CSV · объекты · профиль · интервал'
        '  /  ! — ошибки или расхождение данных, * — превышен период. Шкалы независимы.</text>',
    ]
    for panel, (key, title, color) in enumerate(panels):
        x = 20 + 580 * (panel % 2)
        y = 78 + panel_height * (panel // 2)
        maximum = max(row[key] for row in rows) or 1
        lines.append(
            f'<rect x="{x}" y="{y}" width="560" height="{panel_height - 12}" '
            'rx="8" fill="white"/>'
        )
        lines.append(
            f'<text x="{x + 14}" y="{y + 26}" font-size="17" '
            f'font-weight="bold">{title}</text>'
        )
        for index, row in enumerate(rows, start=1):
            value = row[key]
            width = 228 * value / maximum
            baseline = y + 24 + index * 30
            mark = "" if row["verified"] else "! "
            if row["overrun_cycles"]:
                mark += "* "
            label = (
                f"{mark}{index} · {row['objects']} · {row['profile']} · "
                f"{row['interval']:g} с"
            )
            lines.append(
                f'<text x="{x + 14}" y="{baseline}" font-size="14">{escape(label)}</text>'
                f'<rect x="{x + 218}" y="{baseline - 13}" width="{width:.2f}" '
                f'height="15" rx="3" fill="{color}"/>'
                f'<text x="{x + 458}" y="{baseline}" font-size="14">{value:.5g}</text>'
            )
    return "\n".join([*lines, "</svg>"])


def markdown(rows: list[dict], *, comparison: bool) -> str:
    title = "Сравнение прогонов" if comparison else "Отчёт о нагрузке"
    lines = [
        f"# ZUNAMI №4 · {title}",
        "",
        "Синтетические объекты, два источника, HTTP API и отдельный PostgreSQL. "
        "Скорость рассчитана по фактически сохранённым точкам.",
        "",
        "[Сводка JSON](summary.json) · [Таблица CSV](summary.csv)",
    ]
    if not comparison:
        lines[-1] += " · [Запросы](attempts.csv)"
        if rows[0]["history_p95_ms"] is not None:
            lines[-1] += " · [История](history.csv)"
    lines.extend([
        "",
        "![Графики производительности](performance.svg)",
        "",
        "| № | Объекты | POST/с | Точек/с | Среднее, мс | p50, мс | p95, мс | p99, мс | Ошибки, % |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for index, row in enumerate(rows, 1):
        lines.append(
            f"| {index} | {row['objects']} | {row['requests_per_second']:.2f} | "
            f"{row['metrics_per_second']:.2f} | {row['mean_ms']:.2f} | "
            f"{row['p50_ms']:.2f} | {row['p95_ms']:.2f} | {row['p99_ms']:.2f} | "
            f"{row['error_percent']:.2f} |"
        )
    for index, row in enumerate(rows, 1):
        check = "Сверка пройдена" if row["verified"] else "Сверка не пройдена"
        statuses = []
        for code, count in row["http_statuses"].items():
            statuses.append(f"HTTP {code} — {count}")
        status_text = ", ".join(statuses) or "HTTP-ответов нет"
        lines.extend([
            "",
            f"## {index}. {row['objects']} объектов · {row['profile']}",
            "",
            f"**{check}.** Циклов с превышением периода — "
            f"{row['overrun_cycles']} из {row['cycles']}.",
            "",
            f"- Старт UTC {row['started_utc']}, длительность {row['duration_s']:.3f} с.",
            f"- Период {row['interval']:g} с, циклов прогрева — {row['warmup']}, "
            f"пакет до {row['batch_size']} точек, параллелизм {row['parallel']}, "
            f"seed {row['seed']}.",
            f"- POST {row['requests']}, ошибок {row['errors']}, без ответа "
            f"{row['no_response']}. {status_text}.",
            f"- Точек по плану {row['expected_samples']}, отправлено с повторами "
            f"{row['sent_samples']}, подтверждено {row['acknowledged_samples']}, "
            f"в БД {row['saved_samples']}, событий {row['saved_events']}.",
        ])
        if row["history_p95_ms"] is not None:
            lines.append(f"- p95 чтения истории {row['history_p95_ms']:.2f} мс.")
        if row["requests"] < 100:
            lines.append("- Меньше 100 запросов. p99 совпадает с максимумом выборки.")
    return "\n".join(lines) + "\n"


def export(directory: Path, rows: list[dict], result: Measurement | None = None) -> None:
    directory.mkdir(parents=True, exist_ok=False)
    if result is not None:
        write_csv(directory / "attempts.csv", [asdict(item) for item in result.attempts])
        if result.history_ms:
            probes = []
            for cycle, latency in enumerate(result.history_ms):
                probes.append({"cycle": cycle, "history_ms": latency})
            write_csv(directory / "history.csv", probes)
        content = rows[0]
    else:
        content = rows
    serialized = json.dumps(content, ensure_ascii=False, indent=2, allow_nan=False)
    (directory / "summary.json").write_text(serialized + "\n", encoding="utf-8")
    write_csv(directory / "summary.csv", rows)
    (directory / "performance.svg").write_text(chart(rows), encoding="utf-8")
    report = markdown(rows, comparison=result is None)
    (directory / "README.md").write_text(report, encoding="utf-8")
