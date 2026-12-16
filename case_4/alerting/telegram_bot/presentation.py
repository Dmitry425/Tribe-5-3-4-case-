"""Telegram menu and human-readable cards."""
from datetime import datetime, timedelta, timezone
from sqlite3 import Row
import time

from contracts.v1.models import Latest
from .rules import EPOCH

VLADIVOSTOK = timezone(timedelta(hours=10))
DEMO_THRESHOLDS = {"cpu": (80, 70), "memory": (85, 75)}
DEMO_BUTTON = "🧪 Новый демо-замер"
SCENARIO_BUTTON = "🎬 Показать сбой"
LAST_BUTTON = "📊 Последний замер"
HELP_BUTTON = "ℹ️ Справка"
READING_PAGE_SIZE = 6
MENU_TEXT = "Zunami · мониторинг контейнеров\nВыбери действие на клавиатуре под полем сообщения."
MENU_MARKUP = {"keyboard": [[{"text": SCENARIO_BUTTON}], [{"text": DEMO_BUTTON}],
                            [{"text": LAST_BUTTON}, {"text": HELP_BUTTON}]],
               "resize_keyboard": True, "is_persistent": True}
DEMO_REFRESH_MARKUP = {"inline_keyboard": [[{"text": "🔄 Обновить", "callback_data": "demo:refresh"}]]}


def render_demo_alert(cpu: int, memory: int, observed: float, active: bool) -> str:
    title = "🟠 Высокая нагрузка" if active else "🟢 Нагрузка в норме"
    lines = [f"<b>{title}</b> · <code>demo-container</code>", "<i>🧪 Тестовый сценарий</i>", ""]
    for key, label, value in (("cpu", "CPU", cpu), ("memory", "Память", memory)):
        line = f"<b>{label}</b> {value:g}%"
        if active:
            line += f" · порог {DEMO_THRESHOLDS[key][0]:g}%"
        lines.append(line)
    stamp = datetime.fromtimestamp(observed, VLADIVOSTOK).strftime("%d.%m.%Y в %H:%M:%S")
    lines.extend(["", f"Замер {stamp} · Владивосток"])
    return "\n".join(lines)


def render_demo_reading(heading: str, cpu: float, memory: float, observed: float | None = None) -> str:
    lines = [heading, "Контейнер: demo-container", f"CPU: {cpu:g}%", f"Память: {memory:g}%"]
    if observed is not None:
        stamp = datetime.fromtimestamp(observed, VLADIVOSTOK).strftime("%d.%m.%Y %H:%M:%S")
        lines.append(f"Время: {stamp} (Владивосток)")
    return "\n".join(lines)


def reading_age(observed: float) -> str:
    elapsed = max(0, int(time.time() - observed))
    for divisor, unit in ((86400, "д"), (3600, "ч"), (60, "мин")):
        if elapsed >= divisor:
            return f"{elapsed // divisor} {unit} назад"
    return f"{elapsed} с назад"


def render_v1_reading(row: Row, latest: Latest | None) -> str:
    lines = ["📊 Последний замер", f"Объект: {row['name']}"]
    if latest and latest.sample is None:
        return "\n".join((*lines, "Замеров пока нет."))
    if latest:
        sample = latest.sample
        labels = {"ok": "Свежие данные", "high_cpu": "Высокий CPU",
                  "stopped": "Остановлен", "no_data": "Нет свежих данных"}
        lines.append(labels[latest.status])
        cpu, memory, observed = sample.cpu_pct, sample.memory_used_bytes, sample.observed_at
    else:
        cpu, memory = row["cpu"], row["memory_bytes"]
        observed = EPOCH + timedelta(microseconds=row["observed_us"])
        lines.append("Сохранённый замер · статус свежести API недоступен")
    if cpu is not None:
        lines.append(f"CPU: {cpu:g}%")
    if memory is not None:
        lines.append(f"Память: {int(memory):,} байт".replace(",", " "))
    lines.append(f"Время: {observed.astimezone(VLADIVOSTOK):%d.%m.%Y %H:%M:%S.%f} (Владивосток)")
    return "\n".join(lines)
