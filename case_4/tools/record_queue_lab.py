"""Run from case_4 with the project and agent requirements. No external traffic."""
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from agent.api_client import APIClient
from agent.batch import build_batch
from agent.persistent_queue import PersistentQueue
from agent.sender import send_once
from alerting.telegram_bot.storage import Store
from alerting.telegram_bot.telegram import TelegramError, deliver_next
from contracts.v1.models import Batch, Feed
from mock_api.store import Store as Receiver

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend/labs/data/queue-results.json"


def check(ok, text):
    if not ok:
        raise ValueError(text)


def event(index, cpu):
    return dict(sequence=index, source_id="sim", sample=dict(
        object_id="vm-sim.api", cpu_pct=cpu, memory_used_bytes=67108864,
        observed_at=f"2026-01-01T10:00:{index:02d}Z",
        runtime_state="running"))


def agent_record(folder):
    queue = PersistentQueue(folder / "agent.db")
    receiver = Receiver(datetime(2026, 1, 1, tzinfo=timezone.utc))
    a, b = [build_batch("sim", [event(i, cpu)["sample"]])
            for i, cpu in [(1, 95), (2, 18)]]
    attempts, receipts, frames = [], [], []

    def post(url, data, **kwargs):
        # Приёмник записал A, но клиент не получил первый ответ.
        attempts.append(data)
        receipt = receiver.ingest(Batch.model_validate_json(data), datetime(2026, 1, 2, tzinfo=timezone.utc))
        if len(attempts) == 1:
            raise requests.ConnectionError()
        response = Mock(status_code=200)
        response.json.return_value = receipt.model_dump(mode="json")
        receipts.append(receipt.result)
        return response

    def snapshot(created):
        frames.append(dict(created=created, waiting=queue.count(), confirmed=len(receipts),
                           attempts=len(attempts), dropped=queue.dropped_count()))

    client = APIClient("http://localhost", "sim", "test")
    client.session.post = Mock(side_effect=post)
    try:
        check(queue.enqueue(a) and send_once(queue, client) == "retry", "Retry A")
        snapshot(1)
        check(queue.enqueue(b), "Queue B")
        snapshot(2)
        queue = PersistentQueue(queue.path)
        check(queue.peek()[1] == a, "Lost A on reopen")
        snapshot(2)
        check(send_once(queue, client) == "sent" and queue.peek()[1] == b, "FIFO")
        snapshot(2)
        check(send_once(queue, client) == "sent", "Send B")
        snapshot(2)
    finally:
        client.close()
    check(attempts == [a.encode(), a.encode(), b.encode()], "Payload or UUID changed")
    check(receipts == ["duplicate", "accepted"] and len(receiver.batches) == 2, "Receipts")
    full = PersistentQueue(folder / "full.db", capacity=2)
    check(full.enqueue(a) and full.enqueue(b) and not full.enqueue(a), "Capacity")
    check(full.dropped_count() == 1 and full.count() == 2 and full.peek()[1] == a, "Overflow")
    full.acknowledge(full.peek()[0])
    check(full.peek()[1] == b, "Missing B after overflow")
    return dict(frames=frames, receipts=receipts, overflow=full.dropped_count(), fifo=True, uuid=True)


def apply(store, seq, cpu):
    page = Feed.model_validate(dict(items=[event(seq, cpu)], next_cursor=seq))
    return store.apply_page(seq - 1, page)


def worker_record(folder):
    path = folder / "worker.db"
    store = Store(path, "1")
    fake = Mock()
    fake.call.side_effect = [TelegramError(503), {"message_id": 11}, {"message_id": 12}]
    frames = []

    def snapshot():
        rows = store.db.execute("SELECT status,attempts FROM queue ORDER BY id").fetchall()
        counts = [sum(row[0] == state for row in rows) for state in ("pending", "sent", "failed")]
        frames.append(dict(created=len(rows), waiting=counts[0], confirmed=counts[1],
                           failed=counts[2], cursor=store.cursor(), attempts=sum(r[1] for r in rows)))

    with patch("alerting.telegram_bot.telegram.time.time") as clock:
        try:
            clock.return_value = 100
            apply(store, 1, 95)
            deliver_next(store, fake, "1")
            snapshot()
            apply(store, 2, 18)
            snapshot()
            store.db.close()
            store = Store(path, "1")
            snapshot()
            check(store.cursor() == 2 and not deliver_next(store, fake, "1"), "Cursor / backoff")
            clock.return_value = 102
            for _ in range(2):
                check(deliver_next(store, fake, "1"), "Retry missing")
                snapshot()
            ids = [row[0] for row in store.db.execute("SELECT telegram_message_id FROM queue ORDER BY id")]
            check(ids == [11, 12] and fake.call.call_count == 3, "Delivery order")
            check(fake.call.call_args_list[0] == fake.call.call_args_list[1], "Different retry")
        finally:
            store.db.close()

        other = Store(folder / "errors.db", "1")
        try:
            apply(other, 1, 95)
            fake.call.side_effect = [TelegramError(429, 17), TelegramError(403)]
            deliver_next(other, fake, "1")
            check(other.next_due(118) is None and other.next_due(119) is not None, "retry_after")
            clock.return_value = 119
            deliver_next(other, fake, "1")
            check(other.db.execute("SELECT status FROM queue").fetchone()[0] == "failed", "403")
        finally:
            other.db.close()
    return dict(frames=frames, ordered=True, rateLimitSeconds=17, forbidden="failed")


def record(sha):
    with TemporaryDirectory() as temp:
        result = dict(version=1, revision=sha, agent=agent_record(Path(temp)),
                      worker=worker_record(Path(temp)))
    for key in ("agent", "worker"):
        rows = result[key]["frames"]
        check([r["waiting"] for r in rows] == [1, 2, 2, 1, 0], "Unexpected queue depth")
        check(all(r["waiting"] + r["confirmed"] == r["created"] for r in rows), "Balance")
    return result


if __name__ == "__main__":
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    data = record(sha)
    OUT.parent.mkdir(exist_ok=True, parents=True)
    temp = OUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temp.replace(OUT)
    print("Both SQLite tests passed:", OUT.name)
