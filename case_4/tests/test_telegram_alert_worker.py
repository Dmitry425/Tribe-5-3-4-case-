import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from alerting.telegram_bot.feed import FeedClient, FeedError, poll_feed
from alerting.telegram_bot.storage import Store
from alerting.telegram_bot.telegram import Telegram, TelegramError, deliver_next
from contracts.v1.models import Feed


def event(sequence, cpu, *, microsecond=None, name="vm-sim.api", state="running"):
    timestamp = sequence if microsecond is None else microsecond
    return {
        "sequence": sequence,
        "source_id": "sim",
        "sample": {
            "object_id": name,
            "observed_at": f"2026-12-13T04:00:00.{timestamp:06d}Z",
            "runtime_state": state,
            "cpu_pct": cpu,
            "memory_used_bytes": 2048 if state == "running" else None,
        },
    }


def page(after, *events):
    cursor = events[-1]["sequence"] if events else after
    return Feed.model_validate({"items": list(events), "next_cursor": cursor})


class SQLiteTest(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.path = Path(state.name) / "alerts.sqlite3"
        self.store = Store(self.path, "1")

    def tearDown(self):
        self.store.db.close()

    def restart(self, devops=None):
        self.store.db.close()
        self.store = Store(self.path, "1", devops)

    def test_threshold_with_restart_late_points_and_independent_objects(self):
        self.store.apply_page(0, page(0, event(1, 84.9), event(2, 85)))
        self.restart()
        self.assertEqual(self.store.cursor(), 2)
        samples = [
            event(3, 91), event(4, None), event(5, None, state="stopped"),
            event(6, 0, microsecond=5), event(7, 0, microsecond=1),
            event(8, 92, name="vm-b.echo"), event(9, 84.9), event(10, 85), event(11, 0),
        ]
        self.assertEqual(self.store.apply_page(2, page(2, *samples)), 4)
        self.assertEqual(self.store.apply_page(11, page(11)), 0)
        self.assertEqual(self.store.cursor(), 11)
        incidents = self.store.db.execute(
            "SELECT object_id, opening_sequence, closed_sequence FROM incident ORDER BY opening_sequence"
        )
        self.assertEqual(list(map(tuple, incidents)), [
            ("vm-sim.api", 2, 9), ("vm-b.echo", 8, None), ("vm-sim.api", 10, 11),
        ])
        messages = self.store.db.execute("SELECT text FROM queue ORDER BY id").fetchall()
        self.assertEqual(len(messages), 5)
        self.assertIn("Память: 2 048 байт", messages[0][0])
        self.assertIn("04:00:00.000002Z", messages[0][0])
        self.assertIn("CPU: 0%", messages[-1][0])

    def test_page_transaction_rolls_back_before_cursor_update(self):
        self.store.db.executescript("""
            CREATE TRIGGER break_page BEFORE UPDATE ON feed_cursor
            BEGIN SELECT RAISE(ABORT, 'test'); END;
        """)
        incoming = page(0, event(1, 95))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.apply_page(0, incoming)
        self.restart()
        self.assertEqual(self.store.cursor(), 0)
        for table in ("incident", "feed_reading", "queue"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        self.store.db.execute("DROP TRIGGER break_page")
        self.assertEqual(self.store.apply_page(0, incoming), 1)
        with self.assertRaises(RuntimeError):
            self.store.apply_page(0, incoming)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 1)

    @patch("alerting.telegram_bot.telegram.time.time")
    def test_delivery_backoff_chat_order_and_restart(self, clock):
        self.restart(devops="2")
        self.store.apply_page(0, page(0, event(1, 85), event(2, 30), event(3, 99, name="vm-b.echo")))
        telegram = Mock()
        telegram.call.side_effect = [
            TelegramError(429, 17), {"message_id": 101}, {"message_id": 102},
            {"message_id": 103}, TelegramError(503), {"message_id": 104},
            TelegramError(403), {"message_id": 105},
        ]

        clock.return_value = 100
        for _ in range(4):
            self.assertTrue(deliver_next(self.store, telegram, "1"))
        self.assertFalse(deliver_next(self.store, telegram, "1"))
        self.restart(devops="2")

        clock.return_value = 117
        self.assertTrue(deliver_next(self.store, telegram, "1"))
        self.assertTrue(deliver_next(self.store, telegram, "1"))
        self.assertTrue(deliver_next(self.store, telegram, "1"))
        self.assertFalse(deliver_next(self.store, telegram, "1"))
        clock.return_value = 119
        self.assertTrue(deliver_next(self.store, telegram, "1"))
        self.assertFalse(deliver_next(self.store, telegram, "1"))
        attempts = telegram.call.call_args_list
        self.assertEqual([call.kwargs["chat_id"] for call in attempts], ["1", "2", "2", "2", "1", "1", "1", "1"])
        self.assertEqual(attempts[0].kwargs["text"], attempts[5].kwargs["text"])
        self.assertEqual(attempts[4].kwargs["text"], attempts[7].kwargs["text"])
        rows = list(map(tuple, self.store.db.execute(
            "SELECT status, attempts, telegram_message_id, last_error, failed_at FROM queue ORDER BY id"
        )))
        self.assertEqual(rows[0][:3], ("sent", 2, 104))
        self.assertEqual(rows[2], ("failed", 1, None, "Telegram API: HTTP 403", 117))
        self.assertEqual([row[2] for row in rows], [104, 101, None, 102, 105, 103])


class FeedTest(unittest.TestCase):
    def setUp(self):
        self.client = FeedClient("http://mock", "worker")

    @patch("alerting.telegram_bot.feed.urlopen")
    def test_request_authorization_and_invalid_pages(self, open_url):
        open_url.return_value = io.BytesIO(json.dumps({
            "items": [event(1, 0, name="a" * 96)], "next_cursor": 1,
        }).encode())
        self.assertEqual(self.client.page(0).items[0].sample.cpu_pct, 0)
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "http://mock/api/v1/events?after=0&limit=100")
        self.assertEqual(request.get_header("Authorization"), "Bearer worker")
        cases = [
            {"items": [event(1, 0)], "next_cursor": 2},
            {"items": [event(2, 0), event(1, 0)], "next_cursor": 1},
            {"items": [event(1, "0")], "next_cursor": 1},
        ]
        for body in cases:
            with self.subTest(body=body):
                open_url.return_value = io.BytesIO(json.dumps(body).encode())
                with self.assertRaises(FeedError) as error:
                    self.client.page(0)
                self.assertTrue(error.exception.retry)

    @patch("alerting.telegram_bot.feed.urlopen")
    def test_api_errors(self, open_url):
        for status in (401, 403, 422, 409, 503):
            with self.subTest(status=status):
                open_url.side_effect = HTTPError(
                    "http://mock", status, "", {}, io.BytesIO(b'{"code":"cursor_ahead"}'),
                )
                with self.assertRaisesRegex(FeedError, str(status)) as error:
                    self.client.page(99)
                self.assertEqual(error.exception.retry, status == 503)
        open_url.side_effect = URLError(TimeoutError())
        with self.assertRaises(FeedError) as error:
            self.client.page(99)
        self.assertTrue(error.exception.retry)
        open_url.side_effect = None
        open_url.return_value = io.BytesIO(b"{")
        with self.assertRaises(FeedError) as error:
            self.client.page(99)
        self.assertTrue(error.exception.retry)

    def test_poll_drains_full_pages_and_waits_after_error_or_short_page(self):
        client, store, stop = Mock(), Mock(), Mock()
        stop.is_set.side_effect = [False, False, False, False, True]
        store.cursor.side_effect = [0, 0, 100, 200]
        client.page.side_effect = [
            FeedError("retry", retry=True), page(0, *(event(i, 0) for i in range(1, 101))),
            page(100, *(event(i, 0) for i in range(101, 201))), page(200),
        ]
        poll_feed(client, store, stop)
        self.assertEqual([call.args[0] for call in store.apply_page.call_args_list], [0, 100, 200])
        self.assertEqual([call.args for call in stop.wait.call_args_list], [(2,), (2,)])

    @patch("alerting.telegram_bot.telegram.urlopen")
    def test_telegram_rate_limit_payload_and_safe_error(self, open_url):
        open_url.side_effect = HTTPError(
            "https://api.telegram.org/bot123:test", 429, "", {},
            io.BytesIO(b'{"error_code":429,"parameters":{"retry_after":17}}'),
        )
        with self.assertRaises(TelegramError) as error:
            Telegram("123:test").call("sendMessage", chat_id="1")
        self.assertEqual((error.exception.code, error.exception.retry_after), (429, 17))
        self.assertNotIn("123:test", str(error.exception))


if __name__ == "__main__":
    unittest.main()
