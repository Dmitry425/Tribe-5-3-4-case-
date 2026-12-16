# Постоянная FIFO-очередь на локальном диске ВМ.
# Пакеты хранятся до подтверждения доставки, даже при перезапуске агента.
import logging
import sqlite3

from contextlib import closing
from pathlib import Path


logger = logging.getLogger(__name__)  # Журнал данного модуля.


class PersistentQueue:

    def __init__(self, path, capacity=10000):
        self.path = Path(path)  # Объект для удобной работы с путями.
        self.capacity = capacity  # Максимум пакетов, а не байтов на диске.

        if capacity < 1:
            raise ValueError("Invalid queue capacity")

        # Создаём родительские каталоги, если их ещё нет.
        self.path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        # closing закрывает соединение. Контекст db фиксирует успешные
        # изменения или откатывает незавершённую транзакцию при исключении.
        with closing(self.connect()) as db, db:
            # ID определяет порядок доставки; payload хранит исходный JSON.
            db.execute("""
                CREATE TABLE IF NOT EXISTS queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload TEXT NOT NULL
                )
            """)

            # Отдельная таблица для постоянного счётчика отклонённых пакетов.
            db.execute("""
                CREATE TABLE IF NOT EXISTS queue_state (
                    id INTEGER PRIMARY KEY,
                    dropped_batches INTEGER NOT NULL
                )
            """)

            # Не сбрасываем ранее накопленный счётчик при повторном запуске.
            db.execute("""
                INSERT OR IGNORE INTO queue_state
                VALUES (1, 0)
            """)

    def connect(self):
        # Новое соединение на операцию: потоки не используют один объект SQLite.
        # timeout — время ожидания освобождения блокировки базы.
        return sqlite3.connect(self.path, timeout=5)

    def enqueue(self, payload):
        # Enqueue — добавить пакет в конец очереди.
        with closing(self.connect()) as db, db:
            # Начинаем транзакцию записи до проверки размера очереди.
            # Это согласует проверку лимита и последующее добавление записи.
            db.execute("BEGIN IMMEDIATE")

            count = db.execute(
                "SELECT COUNT(*) FROM queue"
            ).fetchone()[0]  # fetchone возвращает одну строку результата.

            if count >= self.capacity:
                # При переполнении сохраняем старые пакеты, отклоняем новый.
                db.execute("""
                    UPDATE queue_state
                    SET dropped_batches = dropped_batches + 1
                    WHERE id = 1
                """)

                logger.warning("Queue full: new batch dropped")
                return False

            # ? — параметр SQL; значение передаётся отдельно от текста запроса.
            # (payload,) — кортеж из одного элемента, запятая обязательна.
            db.execute(
                "INSERT INTO queue (payload) VALUES (?)",
                (payload,)
            )

            return True

    def peek(self):
        # Peek — посмотреть первый элемент, не удаляя его.
        # FIFO (First In, First Out): первым отдаём пакет с наименьшим ID.
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT id, payload
                FROM queue
                ORDER BY id
                LIMIT 1
            """).fetchone()  # Кортеж (id, payload) или None.

    def acknowledge(self, row_id):
        # ACK (Acknowledgement) — подтверждение доставки.
        # Этот метод вызывается отправителем только после успешной квитанции API.
        with closing(self.connect()) as db, db:
            # Удаляем запись только если она является текущей головой очереди.
            result = db.execute("""
                DELETE FROM queue
                WHERE id = ?
                AND id = (SELECT MIN(id) FROM queue)
            """, (row_id,))

            if result.rowcount != 1:
                raise ValueError("Invalid queue acknowledgement")

    def count(self):
        # Количество пакетов, ожидающих доставки.
        with closing(self.connect()) as db:
            return db.execute(
                "SELECT COUNT(*) FROM queue"
            ).fetchone()[0]

    def dropped_count(self):
        # Сколько пакетов было отклонено из-за переполнения за всё время.
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT dropped_batches
                FROM queue_state
                WHERE id = 1
            """).fetchone()[0]
