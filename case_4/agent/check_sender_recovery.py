import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call

import requests

from agent.main import sender_loop
from agent.persistent_queue import PersistentQueue


class FakeStop:
    """Имитирует ожидание без реальных задержек."""

    def __init__(self, queue, limit=20):
        self.queue = queue
        self.limit = limit
        self.waits = []
        self.heads = []
        self.stopped = False

    def is_set(self):
        return self.stopped

    def wait(self, seconds):
        self.waits.append(seconds)

        # Проверяем состояние очереди непосредственно на диске.
        reopened = PersistentQueue(self.queue.path)
        self.heads.append(reopened.peek())

        # Завершаем тест при пустой очереди или достижении лимита.
        if seconds == 1 or len(self.waits) >= self.limit:
            self.stopped = True

        return self.stopped


def http_error(status):
    """Создаёт искусственную HTTP-ошибку."""

    response = requests.Response()
    response.status_code = status

    return requests.HTTPError(
        f"HTTP {status}",
        response=response
    )


class SenderRecoveryTests(unittest.TestCase):

    def setUp(self):
        # Для каждого теста создаём отдельную SQLite-базу.
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

        self.queue = PersistentQueue(
            Path(self.directory.name) / "queue.sqlite3"
        )

        self.first = json.dumps({
            "batch_id": "test-first",
            "samples": []
        })

        self.second = json.dumps({
            "batch_id": "test-second",
            "samples": []
        })

        self.queue.enqueue(self.first)
        self.queue.enqueue(self.second)

    def test_permanent_error_recovery(self):
        # Сервер сначала возвращает 403, затем принимает пакеты.
        client = Mock()

        client.send_batch.side_effect = [
            http_error(403),
            {"batch_id": "test-first", "result": "accepted"},
            {"batch_id": "test-second", "result": "accepted"}
        ]

        stop = FakeStop(self.queue)

        sender_loop(self.queue, client, stop)

        # После ошибки первый пакет сохранился на диске.
        self.assertEqual(stop.heads[0][1], self.first)

        # Повтор произошёл через 60 секунд (имитация).
        self.assertEqual(stop.waits, [60, 1])

        # Первый пакет повторён без изменений.
        # Второй отправлен только после первого.
        self.assertEqual(
            client.send_batch.call_args_list,
            [
                call(self.first),
                call(self.first),
                call(self.second)
            ]
        )

        self.assertEqual(self.queue.count(), 0)

    def test_persistent_conflict(self):
        # Постоянная ошибка 409 не должна уничтожать данные.
        client = Mock()

        client.send_batch.side_effect = http_error(409)

        stop = FakeStop(self.queue, limit=3)

        sender_loop(self.queue, client, stop)

        self.assertEqual(stop.waits, [60, 60, 60])
        self.assertEqual(self.queue.count(), 2)
        self.assertEqual(self.queue.peek()[1], self.first)
        self.assertEqual(self.queue.dropped_count(), 0)

    def test_temporary_errors(self):
        # Проверяем сетевую ошибку, HTTP 503 и повторный пакет.
        client = Mock()

        client.send_batch.side_effect = [
            requests.ConnectionError(),
            http_error(503),
            {"batch_id": "test-first", "result": "duplicate"},
            {"batch_id": "test-second", "result": "accepted"}
        ]

        stop = FakeStop(self.queue)

        sender_loop(self.queue, client, stop)

        self.assertEqual(stop.waits, [2, 4, 1])
        self.assertEqual(self.queue.count(), 0)

        self.assertEqual(
            client.send_batch.call_args_list,
            [
                call(self.first),
                call(self.first),
                call(self.first),
                call(self.second)
            ]
        )


if __name__ == "__main__":
    unittest.main()