"""SQLite state, per-object CPU incidents and the shared Telegram outbox."""
from datetime import datetime
import json
from pathlib import Path
import random
import sqlite3
import threading
import time

from contracts.v1.models import Feed, Latest

from .presentation import (
    DEMO_REFRESH_MARKUP, DEMO_THRESHOLDS, MENU_MARKUP, MENU_TEXT, READING_PAGE_SIZE,
    VLADIVOSTOK, reading_age, render_demo_alert, render_demo_reading, render_v1_reading,
)
from .rules import RULE_ID, cpu_transition, incident_text, observed_microseconds


class Store:
    def __init__(self, path: str | Path, chat_id: str, devops_chat_id: str | None = None):
        self.thresholds = DEMO_THRESHOLDS
        self.stale_after = 90
        self.chat_id = chat_id
        self.devops_chat_id = devops_chat_id if devops_chat_id != chat_id else None
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS queue (
                id INTEGER PRIMARY KEY, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0, send_after REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS demo_sample (
                id INTEGER PRIMARY KEY, update_id INTEGER NOT NULL UNIQUE,
                cpu INTEGER NOT NULL, memory INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS latest_reading (
                kind TEXT PRIMARY KEY, name TEXT NOT NULL, cpu REAL, memory REAL,
                observed REAL NOT NULL, down INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS command_reply (update_id INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS demo_scenario (
                id INTEGER PRIMARY KEY CHECK(id = 1), incident INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS feed_cursor (
                id INTEGER PRIMARY KEY CHECK(id = 1), value INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO feed_cursor VALUES (1, 0);
            CREATE TABLE IF NOT EXISTS feed_reading (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, source_id TEXT NOT NULL,
                observed_us INTEGER NOT NULL, cpu REAL, memory_bytes TEXT,
                opening_sequence INTEGER
            );
            CREATE TABLE IF NOT EXISTS incident (
                rule_id TEXT NOT NULL, object_id TEXT NOT NULL, opening_sequence INTEGER NOT NULL,
                closed_sequence INTEGER, PRIMARY KEY (rule_id, object_id, opening_sequence)
            );
            CREATE TABLE IF NOT EXISTS chat_limit (
                chat_id TEXT PRIMARY KEY, send_after REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS queue_ready ON queue(status, send_after, id);
        """)
        # Upgrade existing outboxes without discarding pending messages.
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(queue)")}
        additions = {
            "reply_markup": "TEXT", "parse_mode": "TEXT", "edit_message_id": "INTEGER",
            "target_chat_id": "TEXT", "stream_key": "TEXT", "incident_id": "TEXT",
            "telegram_message_id": "INTEGER", "last_error": "TEXT", "failed_at": "REAL",
            "sent_at": "REAL",
        }
        with self.db:
            for column, kind in additions.items():
                if column not in columns:
                    self.db.execute(f"ALTER TABLE queue ADD COLUMN {column} {kind}")
            self.db.execute("CREATE INDEX IF NOT EXISTS queue_stream ON queue(status, stream_key, id)")

    def save_demo_reading(self, cpu: int, memory: int, observed: float) -> None:
        self.db.execute("""
            INSERT INTO latest_reading VALUES ('demo', 'demo-container', ?, ?, ?, 0)
            ON CONFLICT(kind) DO UPDATE SET name=excluded.name, cpu=excluded.cpu, memory=excluded.memory,
                observed=excluded.observed, down=excluded.down
            WHERE excluded.observed >= latest_reading.observed
        """, (cpu, memory, observed))

    def queue_demo(self, update_id: int, *, edit_message_id: int | None = None) -> None:
        with self.lock, self.db:
            if self.db.execute("SELECT 1 FROM demo_sample WHERE update_id = ?", (update_id,)).fetchone():
                return
            previous = self.db.execute("SELECT cpu, memory FROM demo_sample ORDER BY id DESC LIMIT 1").fetchone()
            cpu, memory = (random.randint(10, 99) for _ in range(2))
            if previous:
                # Keep both values different even if the random draw repeats.
                if cpu == previous["cpu"]:
                    cpu = 10 if cpu == 99 else cpu + 1
                if memory == previous["memory"]:
                    memory = 10 if memory == 99 else memory + 1
            self.db.execute("INSERT INTO demo_sample(update_id, cpu, memory) VALUES (?, ?, ?)",
                            (update_id, cpu, memory))
            observed = time.time()
            self.save_demo_reading(cpu, memory, observed)
            text = render_demo_reading("🧪 Демо-замер", cpu, memory, observed)
            self.db.execute("INSERT INTO queue(text, reply_markup, edit_message_id) VALUES (?, ?, ?)",
                            (text, json.dumps(DEMO_REFRESH_MARKUP), edit_message_id))

    def start_demo_scenario(self, update_id: int) -> None:
        with self.lock, self.db:
            if not self.db.execute("INSERT OR IGNORE INTO command_reply VALUES (?)", (update_id,)).rowcount:
                return
            existing = self.db.execute("SELECT incident FROM demo_scenario WHERE id = 1").fetchone()
            incident = existing["incident"] if existing else update_id
            markup = {"inline_keyboard": [
                [{"text": "▶️ Восстановить", "callback_data": f"demo:recover:{incident}"}],
                [{"text": "⚠️ Показать отказ", "callback_data": f"demo:fail:{incident}"}]
            ]}
            if existing:
                text = "Демо-сбой уже показан. Выбери восстановление или отказ."
                self.db.execute("INSERT INTO queue(text, reply_markup) VALUES (?, ?)", (text, json.dumps(markup)))
                return
            self.db.execute("INSERT INTO demo_scenario VALUES (1, ?)", (incident,))
            self.queue_scenario_alert(True, markup)

    def demo_scenario_is_active(self, incident: int) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM demo_scenario WHERE id = 1 AND incident = ?",
                                   (incident,)).fetchone() is not None

    def recover_demo_scenario(self, incident: int, *, recovered: bool = True) -> bool:
        with self.lock, self.db:
            if not self.db.execute("DELETE FROM demo_scenario WHERE id = 1 AND incident = ?", (incident,)).rowcount:
                return False
            if recovered:
                self.queue_scenario_alert(False)
            else:
                cpu = max(93, self.thresholds["cpu"][0])
                memory = max(91, self.thresholds["memory"][0])
                now = time.time()
                self.save_demo_reading(cpu, memory, now)
                stamp = datetime.fromtimestamp(now, VLADIVOSTOK).strftime("%H:%M:%S")
                report = ("📣 Демо · сводка для DevOps\n"
                          "Контейнер: demo-container\n"
                          f"Проблема: CPU {cpu:g}%, память {memory:g}%\n"
                          "Попытка: снять тестовую нагрузку\n"
                          f"Результат: нагрузка осталась высокой · {stamp} (Владивосток)\n"
                          "Следующий шаг: проверить генератор нагрузки на стенде.")
                self.db.execute("INSERT INTO queue(text) VALUES (?)", (report,))
            return True

    def queue_scenario_alert(self, active: bool, markup: dict | None = None) -> None:
        now = time.time()
        if active:
            cpu = max(93, self.thresholds["cpu"][0])
            memory = max(91, self.thresholds["memory"][0])
        else:
            cpu = min(24, self.thresholds["cpu"][1])
            memory = min(42, self.thresholds["memory"][1])
        self.save_demo_reading(cpu, memory, now)
        text = render_demo_alert(cpu, memory, now, active)
        self.db.execute("INSERT INTO queue(text, reply_markup, parse_mode) VALUES (?, ?, 'HTML')",
                        (text, json.dumps(markup) if markup else None))

    def freshness(self, observed: float) -> str:
        if time.time() - observed >= self.stale_after:
            return f"🕒 Данные устарели · замер {reading_age(observed)}"
        return f"🟢 Свежий замер · {reading_age(observed)}"

    def queue_menu_reply(self, update_id: int, command: str, latest: Latest | None = None) -> None:
        with self.lock, self.db:
            inserted = self.db.execute("INSERT OR IGNORE INTO command_reply VALUES (?)", (update_id,))
            if not inserted.rowcount:
                return
            markup = None
            if command == "menu":
                text, markup = MENU_TEXT, json.dumps(MENU_MARKUP)
            elif command == "help":
                text = ("ℹ️ Справка\n\n"
                        "«Показать сбой» запускает демо высокой нагрузки. Под алертом можно посмотреть "
                        "диагностику с успешным восстановлением или со сводкой для DevOps.\n"
                        "«Новый демо-замер» показывает тестовые значения CPU и памяти. "
                        "Нажми «Обновить», чтобы получить новые цифры в этой же карточке.\n"
                        "«Последний замер» показывает данные стенда и даёт выбрать контейнер, "
                        "а до подключения стенда показывает последнее демо.\n\n"
                        "При высокой нагрузке CPU или возвращении к норме бот сам отправит уведомление.\n"
                        "Чтобы снова показать кнопки, отправь /menu.")
            else:
                reading = self.db.execute("SELECT * FROM feed_reading ORDER BY observed_us DESC, id DESC LIMIT 1").fetchone()
                if reading:
                    text = render_v1_reading(reading, latest if latest and latest.object_id == reading["name"] else None)
                    text += "\n\nВыбери объект:"
                    _, buttons = self.container_picker(0)
                    markup = json.dumps(buttons)
                else:
                    text, buttons = self.demo_reading()
                    if buttons:
                        markup = json.dumps(buttons)
            self.db.execute("INSERT INTO queue(text, reply_markup) VALUES (?, ?)", (text, markup))

    def demo_reading(self) -> tuple[str, dict | None]:
        demo = self.db.execute("SELECT * FROM latest_reading WHERE kind = 'demo'").fetchone()
        if demo:
            text = render_demo_reading("🧪 Последний демо-замер", demo["cpu"],
                                       demo["memory"], demo["observed"])
            return f"{text}\n{self.freshness(demo['observed'])}", None
        previous = self.db.execute("SELECT cpu, memory FROM demo_sample ORDER BY id DESC LIMIT 1").fetchone()
        if previous:
            return render_demo_reading("🧪 Последний демо-замер", previous["cpu"], previous["memory"]), None
        return "Замеров пока нет. Нажми «Новый демо-замер», чтобы попробовать.", None

    def container_picker(self, page: int) -> tuple[str, dict]:
        rows = self.db.execute("SELECT id, name FROM feed_reading ORDER BY name LIMIT ? OFFSET ?",
                               (READING_PAGE_SIZE + 1, page * READING_PAGE_SIZE)).fetchall()
        if not rows:
            return "Пока нет контейнеров на этой странице.", {"inline_keyboard": [
                [{"text": "К списку контейнеров", "callback_data": "read:page:0"}]
            ]}
        buttons = [[{"text": row["name"], "callback_data": f"read:container:{row['id']}"}]
                   for row in rows[:READING_PAGE_SIZE]]
        navigation = []
        if page > 0:
            navigation.append({"text": "← Назад", "callback_data": f"read:page:{page - 1}"})
        if len(rows) > READING_PAGE_SIZE:
            navigation.append({"text": "Далее →", "callback_data": f"read:page:{page + 1}"})
        if navigation:
            buttons.append(navigation)
        return "Выбери контейнер, чтобы посмотреть последний замер.", {"inline_keyboard": buttons}

    def reading_view(self, kind: str, number: int, latest: Latest | None = None) -> tuple[str, dict]:
        with self.lock:
            if kind == "page":
                return self.container_picker(number)
            if kind == "demo":
                text, _ = self.demo_reading()
                return text, {"inline_keyboard": []}
            reading = self.db.execute("SELECT * FROM feed_reading WHERE id = ?", (number,)).fetchone()
            markup = {"inline_keyboard": [[{"text": "К списку контейнеров", "callback_data": "read:page:0"}]]}
            if not reading:
                return "Замер по этому контейнеру не найден.", markup
            return render_v1_reading(reading, latest), markup

    def reading_name(self, object_number: int | None = None) -> str | None:
        with self.lock:
            if object_number is None:
                row = self.db.execute(
                    "SELECT name FROM feed_reading ORDER BY observed_us DESC, id DESC LIMIT 1"
                ).fetchone()
            else:
                row = self.db.execute("SELECT name FROM feed_reading WHERE id = ?", (object_number,)).fetchone()
            return row["name"] if row else None

    def cursor(self) -> int:
        with self.lock:
            return self.db.execute("SELECT value FROM feed_cursor WHERE id = 1").fetchone()[0]

    def apply_page(self, after: int, page: Feed) -> int:
        """Commit cursor, latest samples, incidents and their notifications together."""
        queued = 0
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            current = self.db.execute("SELECT value FROM feed_cursor WHERE id = 1").fetchone()[0]
            if current != after:
                raise RuntimeError("Позиция ленты изменилась во время обработки страницы.")
            for event in page.items:
                sample = event.sample
                name = sample.object_id
                observed = observed_microseconds(sample.observed_at)
                previous = self.db.execute(
                    "SELECT observed_us, opening_sequence FROM feed_reading WHERE name = ?", (name,)
                ).fetchone()
                if previous and observed <= previous["observed_us"]:
                    continue
                opening = previous["opening_sequence"] if previous else None
                change = cpu_transition(event, opening)
                if change:
                    opening = change.opening_sequence if change.opened else None
                    if change.opened:
                        inserted = self.db.execute("INSERT OR IGNORE INTO incident VALUES (?, ?, ?, NULL)",
                                                   (RULE_ID, name, change.opening_sequence))
                        notify = bool(inserted.rowcount)
                    else:
                        closed = self.db.execute("""
                            UPDATE incident SET closed_sequence = ?
                            WHERE rule_id = ? AND object_id = ? AND opening_sequence = ? AND closed_sequence IS NULL
                        """, (event.sequence, RULE_ID, name, change.opening_sequence))
                        notify = bool(closed.rowcount)
                    if notify:
                        identity, text = incident_text(event, change)
                        destinations = [self.chat_id]
                        if self.devops_chat_id:
                            destinations.append(self.devops_chat_id)
                        for chat in destinations:
                            self.db.execute("""
                                INSERT INTO queue(text, target_chat_id, stream_key, incident_id) VALUES (?, ?, ?, ?)
                            """, (text, chat, f"{RULE_ID}:{name}", identity))
                        queued += len(destinations)
                memory = str(sample.memory_used_bytes) if sample.memory_used_bytes is not None else None
                self.db.execute("""
                    INSERT INTO feed_reading(name, source_id, observed_us, cpu, memory_bytes, opening_sequence)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET source_id=excluded.source_id, observed_us=excluded.observed_us,
                        cpu=excluded.cpu, memory_bytes=excluded.memory_bytes, opening_sequence=excluded.opening_sequence
                """, (name, event.source_id, observed, sample.cpu_pct, memory, opening))
            if page.items:
                self.db.execute("UPDATE feed_cursor SET value = ? WHERE id = 1", (page.next_cursor,))
        return queued

    def next_due(self, now: float) -> sqlite3.Row | None:
        with self.lock:
            return self.db.execute("""
                SELECT q.* FROM queue AS q
                LEFT JOIN chat_limit AS lim ON lim.chat_id = coalesce(q.target_chat_id, :default_chat)
                WHERE q.status = 'pending' AND q.send_after <= :now AND coalesce(lim.send_after, 0) <= :now
                  AND ((q.stream_key IS NULL AND q.edit_message_id IS NULL) OR NOT EXISTS (
                      SELECT 1 FROM queue AS older
                      WHERE older.status = 'pending' AND older.id < q.id
                        AND coalesce(older.target_chat_id, :default_chat) = coalesce(q.target_chat_id, :default_chat)
                        AND (older.stream_key = q.stream_key OR older.edit_message_id = q.edit_message_id)
                  ))
                ORDER BY q.send_after, q.id LIMIT 1
            """, {"now": now, "default_chat": self.chat_id}).fetchone()

    def update_delivery(self, event: sqlite3.Row, status: str, *, wait: float = 0,
                        reason: str | None = None, message_id: int | None = None,
                        rate_limit: bool = False) -> None:
        now = time.time()
        with self.lock, self.db:
            self.db.execute("""
                UPDATE queue SET status=?, attempts=attempts+1, send_after=?, last_error=?,
                    failed_at=?, telegram_message_id=?, sent_at=? WHERE id=?
            """, (status, now + wait, reason, now if status == "failed" else None,
                  message_id, now if status == "sent" else None, event["id"]))
            if rate_limit:
                self.db.execute("""
                    INSERT INTO chat_limit VALUES (?, ?)
                    ON CONFLICT(chat_id) DO UPDATE SET send_after = max(chat_limit.send_after, excluded.send_after)
                """, (event["target_chat_id"] or self.chat_id, now + wait))
